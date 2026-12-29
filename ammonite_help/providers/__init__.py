from .base import HelpProvider, ProviderRegistry, merge_items
from .gtk_dbus import GtkDbusProvider
from .atspi import AtspiProvider
from .docs import DocsProvider
from .doclog import DoclogProvider


def default_registry(bus=None) -> ProviderRegistry:
    """gtk (org.gtk.Menus/Actions) + atspi (widgets) + docs."""
    reg = ProviderRegistry()
    reg.register(GtkDbusProvider(bus=bus))
    reg.register(AtspiProvider())
    reg.register(DocsProvider())
    reg.register(DoclogProvider(bus=bus))
    return reg


__all__ = [
    "HelpProvider", "ProviderRegistry", "merge_items", "GtkDbusProvider",
    "AtspiProvider", "DocsProvider", "DoclogProvider", "default_registry",
]
