"""A small GTK window for the check on a real display: a field, a button, a list, a password and a delete button."""
import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

window = Gtk.Window(title="Shopping")
window.set_default_size(420, 320)
box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=16)
item, secret = Gtk.Entry(), Gtk.Entry(visibility=False, text="hunter2")
item.get_accessible().set_name("Item")
secret.get_accessible().set_name("Password")
items = Gtk.Label(label="Items:")
add, delete = Gtk.Button(label="Add"), Gtk.Button(label="Delete all")
add.connect("clicked", lambda _: items.set_text(f"{items.get_text()} {item.get_text()}"))
delete.connect("clicked", lambda _: items.set_text("Items: none"))
for part in (item, add, items, secret, delete):
    box.pack_start(part, False, False, 0)
window.add(box)
window.connect("destroy", Gtk.main_quit)
window.show_all()
Gtk.main()
