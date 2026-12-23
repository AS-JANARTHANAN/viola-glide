//! Reading a window: its elements as numbered lines, and the page in a browser.
use super::*;

pub(super) const READ_BUDGET: Duration = Duration::from_millis(2500);

pub(super) fn role_of(t: ControlType) -> Option<&'static str> {
    Some(match t {
        ControlType::Button | ControlType::SplitButton => "button",
        ControlType::Edit => "field",
        ControlType::Hyperlink => "link",
        ControlType::MenuItem => "menu",
        ControlType::ListItem => "item",
        ControlType::TabItem => "tab",
        ControlType::CheckBox => "check",
        ControlType::RadioButton => "radio",
        ControlType::ComboBox => "dropdown",
        ControlType::TreeItem => "tree",
        ControlType::DataItem => "row",
        ControlType::Text => "text",
        ControlType::Document => "doc",
        ControlType::HeaderItem => "header",
        _ => return None,
    })
}

pub(super) const ROLE_TYPES: &[ControlType] = &[
    ControlType::Button,
    ControlType::SplitButton,
    ControlType::Edit,
    ControlType::Hyperlink,
    ControlType::MenuItem,
    ControlType::ListItem,
    ControlType::TabItem,
    ControlType::CheckBox,
    ControlType::RadioButton,
    ControlType::ComboBox,
    ControlType::TreeItem,
    ControlType::DataItem,
    ControlType::Text,
    ControlType::Document,
    ControlType::HeaderItem,
];

/// How much of a document's text the screen shows.
pub(super) const DOC_PREVIEW: usize = 400;

impl WinDesktop {
    pub(super) fn role_condition(&self) -> Result<uiautomation::core::UICondition, uiautomation::Error> {
        let mut cond = None;
        for t in ROLE_TYPES {
            let c = self.auto.create_property_condition(
                UIProperty::ControlType,
                Variant::from(*t as i32),
                None,
            )?;
            cond = Some(match cond {
                None => c,
                Some(prev) => self.auto.create_or_condition(prev, c)?,
            });
        }
        let visible = self.auto.create_property_condition(
            UIProperty::IsOffscreen,
            Variant::from(false),
            None,
        )?;
        let roles = cond.expect("ROLE_TYPES is not empty");
        let control_view = self.auto.get_control_view_condition()?;
        let both = self.auto.create_and_condition(roles, visible)?;
        self.auto.create_and_condition(both, control_view)
    }

    /// The page's document in a browser window (named and on screen), and its URL.
    pub(super) fn page_document(&self, top: &UIElement) -> Option<(UIElement, String)> {
        let cond = self
            .auto
            .create_property_condition(
                UIProperty::ControlType,
                Variant::from(ControlType::Document as i32),
                None,
            )
            .ok()?;
        let docs = top.find_all(TreeScope::Descendants, &cond).ok()?;
        let on_screen: Vec<UIElement> = docs
            .into_iter()
            .filter(|d| {
                d.get_bounding_rectangle()
                    .map(|r| r.get_width() > 0)
                    .unwrap_or(false)
            })
            .collect();
        let doc = on_screen
            .iter()
            .find(|d| !d.get_name().unwrap_or_default().trim().is_empty())
            .or(on_screen.first())?
            .clone();
        let url = doc
            .get_pattern::<UIValuePattern>()
            .and_then(|p| p.get_value())
            .unwrap_or_default();
        Some((doc, url))
    }

    /// Read the window being worked in.
    pub fn snapshot(&mut self) -> Screen {
        // The pinned app closed (or crashed): say so instead of reading whatever window is in front,
        // so the agent never goes looking for it in other apps. A reopened window of it is picked up.
        if self.pinned && !win::is_window(self.target) {
            match win::windows_of(&self.pinned_app).into_iter().next() {
                Some(h) => self.target = h,
                None => {
                    self.nodes.clear();
                    return Screen::closed(&self.pinned_app);
                }
            }
        }
        let h = self.pick();
        let exe = win::exe_of(h);
        let title = win::title_of(h);
        self.nodes.clear();
        let head = format!("Window: {} ({})", tidy(&title, 90), win::app_name(h));
        let others = if self.pinned && self.pinned_app.is_empty() {
            "Only use this selected window.".to_owned()
        } else {
            win::others_line(h)
        };

        let verdict = gates::verdict(&exe, &title);
        if !verdict.is_allowed() {
            let shown_head = "Window: (hidden)".to_string();
            return Screen {
                app: exe,
                title: String::new(),
                header: vec![shown_head, verdict.message(), others],
                elements: Vec::new(),
                truncated: false,
            };
        }

        let mut header = vec![head, others];
        let Ok(top) = self.auto.element_from_handle(handle(h)) else {
            header.push("(this window can't be read)".into());
            return Screen {
                app: exe,
                title,
                header,
                elements: Vec::new(),
                truncated: false,
            };
        };
        let mut root = top.clone();
        let mut serp = false;
        // Chromium windows (browsers, Electron apps) expose page content only once asked: ask, then give the
        // first read a moment to appear. Later reads are immediate, Chromium keeps it on.
        let chromium = win::wake_accessibility(h);
        let mut page = None;
        if chromium {
            let waited = Instant::now();
            loop {
                page = self.page_document(&top);
                if page.is_some() || waited.elapsed() > Duration::from_millis(1500) {
                    break;
                }
                std::thread::sleep(Duration::from_millis(150));
            }
        }
        if gates::is_browser(&exe) {
            if let Some(line) = self.tabs_line(&top) {
                header.push(line);
            }
            if let Some((doc, url)) = page {
                root = doc;
                if !url.is_empty() {
                    serp = url.starts_with("https://www.google.") && url.contains("/search");
                    header.push(format!("Page: {}", tidy(&url, 120)));
                }
            }
        }

        let browser = crate::instant::is_browser(&exe);
        let (elements, truncated) = self.read_elements(&root, serp, browser);
        Screen {
            app: exe,
            title,
            header,
            elements,
            truncated,
        }
    }

    pub(super) fn read_elements(
        &mut self,
        root: &UIElement,
        serp: bool,
        browser: bool,
    ) -> (Vec<Element>, bool) {
        let started = Instant::now();
        let found = (|| -> Result<Vec<UIElement>, uiautomation::Error> {
            let cond = self.role_condition()?;
            let cache = self.auto.create_cache_request()?;
            for p in [
                UIProperty::Name,
                UIProperty::ControlType,
                UIProperty::IsPassword,
                UIProperty::ValueValue,
                UIProperty::SelectionItemIsSelected,
                UIProperty::ToggleToggleState,
            ] {
                cache.add_property(p)?;
            }
            root.find_all_build_cache(TreeScope::Descendants, &cond, &cache)
        })()
        .unwrap_or_default();

        let mut out = Vec::new();
        let mut seen = std::collections::HashSet::new();
        let mut results = 0usize;
        let mut truncated = false;
        for el in found {
            if out.len() >= MAX_NODES || started.elapsed() > READ_BUDGET {
                truncated = true;
                break;
            }
            let Ok(kind) = el.get_cached_control_type() else {
                continue;
            };
            let Some(base_role) = role_of(kind) else {
                continue;
            };
            let mut name = tidy(&el.get_cached_name().unwrap_or_default(), 70);
            if !name.chars().any(char::is_alphanumeric) {
                name.clear(); // icon glyphs only
            }
            let password = el.is_cached_password().unwrap_or(false);
            let mut value = String::new();
            if kind == ControlType::Edit {
                if gates::is_secret_field(&name, password) {
                    value = "[password field: hidden]".into();
                } else if let Ok(v) = el.get_cached_property_value(UIProperty::ValueValue) {
                    value = tidy(&v.get_string().unwrap_or_default(), 70);
                }
            }
            // A document's own text (Notepad, Word): what's already written, so it isn't typed over
            // blindly. Not for a browser's page, whose text is already the elements listed.
            if kind == ControlType::Document && !browser {
                if let Ok(t) = el
                    .get_pattern::<UITextPattern>()
                    .and_then(|p| p.get_document_range())
                    .and_then(|r| r.get_text(DOC_PREVIEW as i32))
                {
                    let n = t.chars().count();
                    value = if t.trim().is_empty() {
                        "(empty)".into()
                    } else if n >= DOC_PREVIEW {
                        format!("{} ... ({DOC_PREVIEW}+ characters)", tidy(&t, 160))
                    } else {
                        format!("{} ({n} characters)", tidy(&t, 160))
                    };
                }
            }
            if matches!(base_role, "text" | "doc") && name.is_empty() && value.is_empty() {
                continue;
            }
            if base_role == "text" && seen.contains(&name) {
                continue; // the label of a button or link already listed
            }
            if name.is_empty() && value.is_empty() && base_role != "field" {
                continue;
            }
            seen.insert(name.clone());
            let mut role = base_role.to_string();
            // State the model needs to see progress: which tab/item is selected, whether a box is ticked.
            if matches!(base_role, "tab" | "item" | "radio" | "tree" | "row")
                && el
                    .get_cached_property_value(UIProperty::SelectionItemIsSelected)
                    .ok()
                    .and_then(|v| TryInto::<bool>::try_into(&v).ok())
                    .unwrap_or(false)
            {
                role.push_str(" current");
            }
            if base_role == "check" {
                if let Some(state) = el
                    .get_cached_property_value(UIProperty::ToggleToggleState)
                    .ok()
                    .and_then(|v| TryInto::<i32>::try_into(&v).ok())
                {
                    role.push_str(if state == 1 { " on" } else { " off" });
                }
            }
            if serp && base_role == "link" && (name.contains("://") || name.contains('›')) {
                results += 1;
                role = format!("result {results}");
            }
            let n = out.len() + 1;
            out.push(Element {
                n,
                role,
                name: name.clone(),
                value,
            });
            self.nodes.push(Node {
                element: el,
                name,
                password,
                kind,
            });
        }
        (out, truncated)
    }
}
