//! Viola on Linux (X11). Everything that decides something is in plain modules that compile and are tested on any
//! system; the calls to the display server and the accessibility service are kept thin.

pub mod access;
pub mod app;
pub mod check;
pub mod dbus;
pub mod desktop;
pub mod guard;
pub mod input;
pub mod keys;
pub mod launch;
pub mod os;
pub mod pc;
pub mod pixels;
pub mod proc;
pub mod rules;
pub mod session;
pub mod tree;
pub mod watch;
pub mod windows;
pub mod wire;
pub mod words;
pub mod x11;
