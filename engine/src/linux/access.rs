//! The accessibility service (AT-SPI) over D-Bus: what is in a window, and asking an app to press or fill something.
//! The names and signatures follow at-spi2-core's interface files.

use std::time::{Duration, Instant};

use super::dbus::{Bus, Fail, Val};
use super::desktop::Pressed;
use super::tree::{Info, Obj, Source};

const ACCESSIBLE: &str = "org.a11y.atspi.Accessible";
const ACTION: &str = "org.a11y.atspi.Action";
const COMPONENT: &str = "org.a11y.atspi.Component";
const DOCUMENT: &str = "org.a11y.atspi.Document";
const EDITABLE: &str = "org.a11y.atspi.EditableText";
const TEXT: &str = "org.a11y.atspi.Text";
const PROPERTIES: &str = "org.freedesktop.DBus.Properties";
const DBUS: &str = "org.freedesktop.DBus";
const LABELLED_BY: i64 = 2;
/// Places are asked for within the window: on their own, apps don't always know where they are on the screen.
const WITHIN_WINDOW: u32 = 1;

/// One question to a busy app may take this long.
const PATIENCE: Duration = Duration::from_millis(1500);
/// One whole read of a window.
const READ_BUDGET: Duration = Duration::from_millis(2500);

/// Actions that press something. Anything else ("expand", "show menu", "delete") is left alone.
const PRESSES: &[&str] = &["click", "press", "activate", "toggle", "jump", "open", "select", "dodefault", "do default"];

pub struct Access {
    bus: Bus,
    until: Instant,
}

/// Asks the desktop where its accessibility bus is, and switches accessibility on for apps that wait for that.
pub fn address(session: &mut Bus) -> Result<String, String> {
    let on = vec![Val::Str("org.a11y.Status".into()), Val::Str("IsEnabled".into()), Val::Any(Box::new(Val::Bool(true)))];
    let _ = session.call("org.a11y.Bus", "/org/a11y/bus", PROPERTIES, "Set", on, PATIENCE);
    let r = session
        .call("org.a11y.Bus", "/org/a11y/bus", "org.a11y.Bus", "GetAddress", vec![], Duration::from_secs(5))
        .map_err(|e| format!("The accessibility service isn't running (is at-spi2-core installed?): {e}"))?;
    r.first().and_then(Val::text).map(str::to_string).ok_or("The accessibility service has no address.".into())
}

fn objects(v: &Val) -> Vec<Obj> {
    v.items()
        .iter()
        .filter_map(|i| match i.items() {
            [bus, path] => Some(Obj { bus: bus.text()?.into(), path: path.text()?.into() }),
            _ => None,
        })
        .filter(|o| o.path != "/org/a11y/atspi/null")
        .collect()
}

/// Which action to use: the first press-like one.
pub fn press_action(names: &[String]) -> Option<usize> {
    PRESSES.iter().find_map(|p| names.iter().position(|n| n.trim().eq_ignore_ascii_case(p)))
}

impl Access {
    pub fn new(bus: Bus) -> Self {
        Access { bus, until: Instant::now() + READ_BUDGET }
    }

    /// Starts the clock for one read.
    pub fn begin(&mut self) {
        self.until = Instant::now() + READ_BUDGET;
    }

    fn ask(&mut self, o: &Obj, interface: &str, member: &str, body: Vec<Val>) -> Result<Vec<Val>, Fail> {
        self.bus.call(&o.bus, &o.path, interface, member, body, PATIENCE)
    }

    fn first(&mut self, o: &Obj, interface: &str, member: &str, body: Vec<Val>) -> Option<Val> {
        self.ask(o, interface, member, body).ok()?.into_iter().next()
    }

    fn property(&mut self, o: &Obj, interface: &str, name: &str) -> Option<Val> {
        self.first(o, PROPERTIES, "Get", vec![Val::Str(interface.into()), Val::Str(name.into())])
    }

    fn pid(&mut self, bus: &str) -> Option<u32> {
        let dbus = Obj { bus: DBUS.into(), path: "/org/freedesktop/DBus".into() };
        self.first(&dbus, DBUS, "GetConnectionUnixProcessID", vec![Val::Str(bus.into())])?.number()?.try_into().ok()
    }

    /// How many apps take part, for `viola doctor`.
    pub fn apps(&mut self) -> Result<Vec<Obj>, String> {
        let root = Obj { bus: "org.a11y.atspi.Registry".into(), path: "/org/a11y/atspi/accessible/root".into() };
        let r = self.ask(&root, ACCESSIBLE, "GetChildren", vec![]).map_err(|e| e.to_string())?;
        Ok(r.first().map(objects).unwrap_or_default())
    }

    /// Asks the app to press it. The names are the untranslated ones; an app in another language still says "click".
    pub fn press(&mut self, o: &Obj) -> Pressed {
        let n = self.property(o, ACTION, "NActions").and_then(|v| v.number()).unwrap_or(0).clamp(0, 10);
        let names: Vec<String> = (0..n as i32)
            .map(|i| {
                let v = self.first(o, ACTION, "GetName", vec![Val::I32(i)]);
                v.as_ref().and_then(Val::text).unwrap_or("").to_string()
            })
            .collect();
        let Some(i) = press_action(&names) else { return Pressed::No };
        match self.ask(o, ACTION, "DoAction", vec![Val::I32(i as i32)]) {
            Ok(r) if r.first().is_some_and(Val::yes) => Pressed::Yes,
            // It said no, or doesn't know the call: nothing was pressed.
            Ok(_) | Err(Fail::Refused(_)) => Pressed::No,
            Err(_) => Pressed::Unclear,
        }
    }

    pub fn set_text(&mut self, o: &Obj, text: &str) -> bool {
        self.first(o, EDITABLE, "SetTextContents", vec![Val::Str(text.into())]).is_some_and(|v| v.yes())
    }

    pub fn append_text(&mut self, o: &Obj, text: &str) -> bool {
        let Some(end) = self.property(o, TEXT, "CharacterCount").and_then(|v| v.number()) else { return false };
        // The length is in bytes.
        let body = vec![Val::I32(end as i32), Val::Str(text.into()), Val::I32(text.len() as i32)];
        self.first(o, EDITABLE, "InsertText", body).is_some_and(|v| v.yes())
    }

    pub fn focus(&mut self, o: &Obj) -> bool {
        self.first(o, COMPONENT, "GrabFocus", vec![]).is_some_and(|v| v.yes())
    }
}

impl Source for Access {
    fn frames(&mut self, pid: u32) -> Vec<Obj> {
        let apps = self.apps().unwrap_or_default();
        let mut out = Vec::new();
        for a in apps {
            if self.pid(&a.bus) == Some(pid) {
                out.extend(self.children(&a, 100).0);
            }
        }
        out
    }

    fn info(&mut self, o: &Obj) -> Option<Info> {
        let role = self.first(o, ACCESSIBLE, "GetRole", vec![])?.number()? as u32;
        let states = self.first(o, ACCESSIBLE, "GetState", vec![])?;
        let half = |i: usize| states.items().get(i).and_then(Val::number).unwrap_or(0) as u64;
        let text = |v: Option<Val>| v.as_ref().and_then(Val::text).unwrap_or("").to_string();
        let name = text(self.property(o, ACCESSIBLE, "Name"));
        let description = text(self.property(o, ACCESSIBLE, "Description"));
        let rect = self.first(o, COMPONENT, "GetExtents", vec![Val::U32(WITHIN_WINDOW)]).and_then(|v| {
            let n: Vec<i32> = v.items().iter().filter_map(Val::number).map(|n| n as i32).collect();
            <[i32; 4]>::try_from(n).ok()
        });
        Some(Info { role, states: half(0) | half(1) << 32, name, description, rect })
    }

    fn children(&mut self, o: &Obj, max: usize) -> (Vec<Obj>, bool) {
        let count = self.property(o, ACCESSIBLE, "ChildCount").and_then(|v| v.number()).unwrap_or(0);
        if count <= 0 {
            return (Vec::new(), false);
        }
        if count as usize > max {
            // A long list: only its start, one by one, instead of all of it in one answer.
            let some = (0..max as i32)
                .map_while(|i| {
                    if self.late() {
                        return None;
                    }
                    self.first(o, ACCESSIBLE, "GetChildAtIndex", vec![Val::I32(i)])
                })
                .flat_map(|v| objects(&Val::Struct(vec![v])))
                .collect();
            return (some, true);
        }
        (self.first(o, ACCESSIBLE, "GetChildren", vec![]).as_ref().map(objects).unwrap_or_default(), false)
    }

    fn labels(&mut self, o: &Obj) -> Vec<String> {
        let Some(set) = self.first(o, ACCESSIBLE, "GetRelationSet", vec![]) else { return Vec::new() };
        let targets: Vec<Obj> = set
            .items()
            .iter()
            .filter(|r| r.items().first().and_then(Val::number) == Some(LABELLED_BY))
            .flat_map(|r| r.items().get(1).map(objects).unwrap_or_default())
            .take(4)
            .collect();
        targets
            .iter()
            .filter_map(|t| self.property(t, ACCESSIBLE, "Name"))
            .filter_map(|v| v.text().map(str::to_string))
            .collect()
    }

    fn placeholder(&mut self, o: &Obj) -> Option<String> {
        let all = self.first(o, ACCESSIBLE, "GetAttributes", vec![])?;
        all.items().iter().find_map(|p| match p {
            Val::Pair(p) if matches!(p.0.text(), Some("placeholder-text" | "placeholder")) => {
                p.1.text().map(str::to_string)
            }
            _ => None,
        })
    }

    fn text(&mut self, o: &Obj, max: i32) -> Option<String> {
        self.first(o, TEXT, "GetText", vec![Val::I32(0), Val::I32(max)])?.text().map(str::to_string)
    }

    fn page_url(&mut self, o: &Obj) -> Option<String> {
        ["DocURL", "URI"].iter().find_map(|k| {
            let v = self.first(o, DOCUMENT, "GetAttributeValue", vec![Val::Str((*k).into())])?;
            v.text().filter(|t| !t.is_empty()).map(str::to_string)
        })
    }

    fn late(&self) -> bool {
        Instant::now() > self.until
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_press_like_actions_are_used() {
        let n = |v: &[&str]| v.iter().map(|s| s.to_string()).collect::<Vec<_>>();
        assert_eq!(press_action(&n(&["show menu", "Click"])), Some(1));
        assert_eq!(press_action(&n(&["activate", "click"])), Some(1));
        assert_eq!(press_action(&n(&["delete", "expand or contract"])), None);
        assert_eq!(press_action(&[]), None);
    }
}
