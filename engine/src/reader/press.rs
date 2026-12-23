//! Pressing, dragging and scrolling: first the control's own way, the mouse only where there is none.
use super::*;

impl WinDesktop {
    /// Real mouse and keyboard input goes to the window in front. If the user is working in another window,
    /// refuse instead of taking it from them (UIA pattern actions still work: they need no focus).
    pub(super) fn take_input(&self) -> Result<(), String> {
        let fg = win::foreground();
        if win::is_window(self.target)
            && fg != self.target
            && !fg.is_invalid()
            && !Self::is_thief(fg)
        {
            return Err(format!(
                "Paused: you're using {} right now, and this step needs the mouse or keyboard in {}. \
                 The agent won't take them from you; bring that window back or let it continue later.",
                win::app_name(fg),
                win::app_name(self.target)
            ));
        }
        self.front();
        if win::foreground() != self.target {
            return Err(format!(
                "Couldn't bring {} to the front for keyboard or mouse input.",
                win::app_name(self.target)
            ));
        }
        Ok(())
    }

    /// Press an element through UI Automation alone: no mouse, works with the window in the background.
    pub(super) fn press(el: &UIElement) -> bool {
        if let Ok(p) = el.get_pattern::<UIInvokePattern>() {
            if p.invoke().is_ok() {
                return true;
            }
        }
        if let Ok(p) = el.get_pattern::<UITogglePattern>() {
            if p.toggle().is_ok() {
                return true;
            }
        }
        if let Ok(p) = el.get_pattern::<UISelectionItemPattern>() {
            if p.select().is_ok() {
                return true;
            }
        }
        if let Ok(p) = el.get_pattern::<UIExpandCollapsePattern>() {
            if p.expand().is_ok() {
                return true;
            }
        }
        false
    }

    /// The same element looked up again (same label and type) after the app rebuilt its screen.
    pub(super) fn refind(&self, node: &Node) -> Option<UIElement> {
        if node.name.is_empty() {
            return None;
        }
        let top = self.auto.element_from_handle(handle(self.target)).ok()?;
        let by_name = self
            .auto
            .create_property_condition(UIProperty::Name, Variant::from(node.name.as_str()), None)
            .ok()?;
        let by_kind = self
            .auto
            .create_property_condition(
                UIProperty::ControlType,
                Variant::from(node.kind as i32),
                None,
            )
            .ok()?;
        let both = self.auto.create_and_condition(by_name, by_kind).ok()?;
        top.find_first(TreeScope::Descendants, &both).ok()
    }

    /// Viola's cursor flies to the middle of the element (and ripples if `press`).
    pub(super) fn show_at(&self, el: &UIElement, press: bool) {
        let Some(c) = &self.cursor else { return };
        if let Ok(r) = el.get_bounding_rectangle() {
            let (w, h) = (r.get_width(), r.get_height());
            if w > 0 && h > 0 {
                c.event(
                    crate::vee::Mood::Working,
                    crate::overlay::ActionCue::Moving,
                    &format!("Moving to {}", tidy(&el.get_name().unwrap_or_default(), 32)),
                );
                c.point(r.get_left() + w / 2, r.get_top() + h / 2);
            }
        }
        if press {
            c.event(
                crate::vee::Mood::Working,
                crate::overlay::ActionCue::Clicking,
                &format!("Click {}", tidy(&el.get_name().unwrap_or_default(), 36)),
            );
            c.tap();
        }
    }

    /// A real click, only if it lands in the window we work in: never through a window that covers it (a
    /// full-screen video, an always-on-top app).
    pub(super) fn click(&self, el: &UIElement) -> Result<(), String> {
        let p = el
            .get_click_point()
            .map_err(|e| format!("click failed: {e}"))?;
        if !win::click_lands_in(self.target, p.get_x(), p.get_y()) {
            let over = win::top_window_at(p.get_x(), p.get_y());
            return Err(format!(
                "Not clicked: {} is covering that spot, and the agent won't click through it.",
                win::app_name(over)
            ));
        }
        el.click().map_err(|e| format!("click failed: {e}"))
    }

    /// A real click (for elements with no pattern to press), then the user's mouse goes back where it was.
    pub(super) fn real_click(&self, el: &UIElement) -> Result<(), String> {
        eprintln!("      (used the real mouse: nothing else could press that; put back after)");
        let was = win::cursor_pos();
        let r = self.click(el);
        win::set_cursor_pos(was);
        r
    }

    /// Tap with Viola's own cursor: the window comes to the front, her cursor flies to the element and it's
    /// pressed through UI Automation; a real click (mouse put back) only if nothing else works.
    pub(super) fn tap_with_cursor(&self, node: &Node) -> Result<(), String> {
        self.take_input()?;
        let _ = node
            .element
            .get_pattern::<uiautomation::patterns::UIScrollItemPattern>()
            .map(|p| p.scroll_into_view());
        self.show_at(&node.element, true);
        if Self::press(&node.element) {
            return Ok(());
        }
        let fresh = self.refind(node);
        if let Some(el) = &fresh {
            self.show_at(el, false);
            if Self::press(el) {
                return Ok(());
            }
        }
        self.real_click(fresh.as_ref().unwrap_or(&node.element))
    }

    pub(super) fn tap(&self, n: usize, approved: bool) -> Result<(), String> {
        let node = self.node(n)?;
        if matches!(
            node.kind,
            ControlType::RadioButton | ControlType::ListItem | ControlType::TabItem
        ) {
            gates::check_select(&node.name, approved)?;
        } else {
            gates::check_tap(&node.name, approved)?;
        }
        if self.takeover && self.cursor.is_some() {
            return self.tap_with_cursor(node);
        }
        if self.takeover {
            // Visible: the window comes to the front and the real mouse clicks the element.
            self.take_input()?;
            let _ = node
                .element
                .get_pattern::<uiautomation::patterns::UIScrollItemPattern>()
                .map(|p| p.scroll_into_view());
            if self.click(&node.element).is_ok() {
                return Ok(());
            }
            if let Some(el) = self.refind(node) {
                if self.click(&el).is_ok() {
                    return Ok(());
                }
            }
            // Couldn't click (off screen, covered): press it through UI Automation instead.
        }
        if Self::press(&node.element) {
            return Ok(());
        }
        // A stale element (the app redrew itself): find it again before falling back to the mouse.
        let fresh = self.refind(node);
        if let Some(el) = &fresh {
            if Self::press(el) {
                return Ok(());
            }
        }
        self.take_input()?;
        fresh
            .as_ref()
            .map(|e| self.click(e))
            .unwrap_or_else(|| self.click(&node.element))
    }

    pub(super) fn drag(&self, n: usize, to: usize) -> Result<(), String> {
        gates::check_drag(&win::exe_of(self.target))?;
        let a = self
            .node(n)?
            .element
            .get_click_point()
            .map_err(|e| e.to_string())?;
        let b = self
            .node(to)?
            .element
            .get_click_point()
            .map_err(|e| e.to_string())?;
        self.take_input()?;
        for p in [&a, &b] {
            if !win::click_lands_in(self.target, p.get_x(), p.get_y()) {
                return Err("Not dragged: another window is covering that spot.".into());
            }
        }
        // Dragging needs the real mouse; Viola's cursor shows where, and the mouse is put back after.
        let was = win::cursor_pos();
        if let Some(c) = &self.cursor {
            c.point(a.get_x(), a.get_y());
            c.tap();
        }
        let mouse = Mouse::new().move_time(400);
        let r = mouse
            .move_to(&a)
            .and_then(|()| mouse.drag_to(MouseButton::LEFT, &b))
            .map_err(|e| e.to_string());
        if let Some(c) = &self.cursor {
            c.point(b.get_x(), b.get_y());
            win::set_cursor_pos(was);
        }
        r
    }

    /// Scroll the window. With Viola's cursor: through the Scroll pattern if the page has one, else a real
    /// wheel with the user's mouse put back after.
    pub(super) fn scroll(&self, down: bool, notches: u32) -> Result<(), String> {
        self.take_input()?;
        let (x, y) = win::center_of(self.target);
        if let Some(c) = &self.cursor {
            c.event(
                crate::vee::Mood::Working,
                crate::overlay::ActionCue::Scrolling,
                if down {
                    "Scrolling down"
                } else {
                    "Scrolling up"
                },
            );
            c.point(x, y);
            if self.scroll_pattern(down, notches) {
                return Ok(());
            }
        }
        // The wheel goes to whatever is under the pointer: not through a window covering this one.
        if !win::click_lands_in(self.target, x, y) {
            return Err(format!(
                "Not scrolled: {} is covering the window, and the agent won't scroll it.",
                win::app_name(win::top_window_at(x, y))
            ));
        }
        if self.cursor.is_none() {
            let previous = win::cursor_pos();
            win::scroll(self.target, down, notches);
            win::set_cursor_pos(previous);
            return Ok(());
        }
        eprintln!("      (used the real mouse wheel: no scroll control here; put back after)");
        let was = win::cursor_pos();
        win::scroll(self.target, down, notches);
        win::set_cursor_pos(was);
        Ok(())
    }

    /// The biggest scrollable part of the window, scrolled through UI Automation; false if it didn't move.
    pub(super) fn scroll_pattern(&self, down: bool, notches: u32) -> bool {
        let Ok(top) = self.auto.element_from_handle(handle(self.target)) else {
            return false;
        };
        let Ok(cond) = self.auto.create_property_condition(
            UIProperty::IsScrollPatternAvailable,
            Variant::from(true),
            None,
        ) else {
            return false;
        };
        let Ok(all) = top.find_all(TreeScope::Subtree, &cond) else {
            return false;
        };
        let area = |e: &UIElement| {
            e.get_bounding_rectangle()
                .map(|r| r.get_width() as i64 * r.get_height() as i64)
                .unwrap_or(0)
        };
        let Some(p) = all
            .iter()
            .filter_map(|e| {
                let p = e.get_pattern::<UIScrollPattern>().ok()?;
                p.is_vertically_scrollable().ok()?.then_some((area(e), p))
            })
            .max_by_key(|(a, _)| *a)
            .map(|(_, p)| p)
        else {
            return false;
        };
        let before = p.get_vertical_scroll_percent().unwrap_or(-1.0);
        let (amount, times) = match (down, notches >= 8) {
            (true, true) => (ScrollAmount::LargeIncrement, 1),
            (false, true) => (ScrollAmount::LargeDecrement, 1),
            (true, false) => (ScrollAmount::SmallIncrement, notches * 3),
            (false, false) => (ScrollAmount::SmallDecrement, notches * 3),
        };
        for _ in 0..times {
            if p.scroll(ScrollAmount::NoAmount, amount).is_err() {
                return false;
            }
        }
        std::thread::sleep(Duration::from_millis(60));
        let after = p.get_vertical_scroll_percent().unwrap_or(-1.0);
        (after - before).abs() > 0.01
    }
}
