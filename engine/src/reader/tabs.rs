//! The tabs of a browser: which there are, going to one, closing some.
use super::*;

impl WinDesktop {
    /// Browser tabs (tab strip items with a name), left to right.
    pub(super) fn tab_items(&self, top: &UIElement) -> Vec<UIElement> {
        let Ok(cond) = self.auto.create_property_condition(
            UIProperty::ControlType,
            Variant::from(ControlType::TabItem as i32),
            None,
        ) else {
            return Vec::new();
        };
        top.find_all(TreeScope::Descendants, &cond)
            .unwrap_or_default()
            .into_iter()
            .filter(|t| !t.get_name().unwrap_or_default().trim().is_empty())
            .filter(|t| {
                // Page tabs inside the document are not browser tabs: they sit below the tab strip.
                t.get_bounding_rectangle().map(|r| r.get_top()).unwrap_or(0)
                    < top
                        .get_bounding_rectangle()
                        .map(|r| r.get_top() + 120)
                        .unwrap_or(i32::MAX)
            })
            .collect()
    }

    pub(super) fn selected(tab: &UIElement) -> bool {
        tab.get_pattern::<UISelectionItemPattern>()
            .and_then(|p| p.is_selected())
            .unwrap_or(false)
    }

    pub(super) fn tabs_line(&self, top: &UIElement) -> Option<String> {
        let tabs = self.tab_items(top);
        if tabs.is_empty() {
            return None;
        }
        let names: Vec<String> = tabs
            .iter()
            .take(30)
            .enumerate()
            .map(|(i, t)| {
                let raw = t.get_name().unwrap_or_default();
                let raw = raw
                    .split(" - Memory usage")
                    .next()
                    .unwrap_or("")
                    .to_string();
                let name = if gates::is_private_title(&raw) {
                    "(private tab)".to_string()
                } else {
                    tidy(&raw, 45)
                };
                format!(
                    "{} {name}{}",
                    i + 1,
                    if Self::selected(t) { " [current]" } else { "" }
                )
            })
            .collect();
        Some(format!("Tabs ({}): {}", tabs.len(), names.join(" · ")))
    }

    pub(super) fn tabs(&mut self, what: TabsOp, keep: &str, matching: &str) -> Result<(), String> {
        let h = if gates::is_browser(&win::exe_of(self.target)) {
            self.target
        } else {
            win::real_windows()
                .into_iter()
                .find(|&w| gates::is_browser(&win::exe_of(w)))
                .ok_or("No browser window is open.")?
        };
        if (self.pinned && self.pinned_app.is_empty() && self.target != h)
            || !crate::local::eligible(h)
        {
            return Err("Protected browser window.".into());
        }
        let top = self
            .auto
            .element_from_handle(handle(h))
            .map_err(|e| format!("Could not read browser: {e}"))?;
        let keep = keep.trim().to_lowercase();
        let matching = matching.trim().to_lowercase();
        let keeps = |t: &UIElement| -> bool {
            if keep.is_empty() || keep == "current" || keep == "this" {
                Self::selected(t)
            } else {
                t.get_name()
                    .unwrap_or_default()
                    .to_lowercase()
                    .contains(&keep)
            }
        };
        let tabs = self.tab_items(&top);
        if tabs.is_empty() {
            return Err("Couldn't read this browser's tabs.".into());
        }
        match what {
            TabsOp::Switch => {
                let tab = tabs
                    .iter()
                    .find(|t| {
                        !matching.is_empty()
                            && t.get_name()
                                .unwrap_or_default()
                                .to_lowercase()
                                .contains(&matching)
                    })
                    .ok_or_else(|| format!("No tab matches '{matching}'."))?;
                tab.get_pattern::<UISelectionItemPattern>()
                    .and_then(|p| p.select())
                    .map_err(|e| format!("switch failed: {e}"))?;
                self.target = h;
                win::force_front(h);
                Ok(())
            }
            TabsOp::CloseOthers | TabsOp::Close => {
                if what == TabsOp::CloseOthers && !tabs.iter().any(&keeps) {
                    return Err(format!("No tab matches '{keep}', so nothing was closed."));
                }
                if what == TabsOp::Close && matching.is_empty() {
                    return Err("close needs match (which tabs).".into());
                }
                let mut closed = 0;
                for _ in 0..80 {
                    // Re-read each time: positions shift as tabs close.
                    let tabs = self.tab_items(&top);
                    let victim = tabs.into_iter().find(|t| match what {
                        TabsOp::CloseOthers => !keeps(t),
                        _ => t
                            .get_name()
                            .unwrap_or_default()
                            .to_lowercase()
                            .contains(&matching),
                    });
                    let Some(victim) = victim else { break };
                    let close_btn = self
                        .auto
                        .create_property_condition(
                            UIProperty::ControlType,
                            Variant::from(ControlType::Button as i32),
                            None,
                        )
                        .ok()
                        .and_then(|c| victim.find_all(TreeScope::Descendants, &c).ok())
                        .and_then(|bs| {
                            bs.into_iter().find(|b| {
                                b.get_name()
                                    .unwrap_or_default()
                                    .to_lowercase()
                                    .contains("close")
                            })
                        });
                    let ok = match close_btn.and_then(|b| b.get_pattern::<UIInvokePattern>().ok()) {
                        Some(p) => p.invoke().is_ok(),
                        None => false,
                    };
                    if !ok {
                        return Err(format!(
                            "Closed {closed} tabs, then couldn't find a close button."
                        ));
                    }
                    closed += 1;
                    std::thread::sleep(Duration::from_millis(250));
                }
                self.target = h;
                win::force_front(h);
                if closed == 0 {
                    Err("No tabs needed closing.".into())
                } else {
                    Ok(())
                }
            }
        }
    }
}
