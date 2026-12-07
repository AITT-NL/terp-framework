import importlib

import terp.core

# A public module imported by name, and a name that only resembles a control.
app_module = importlib.import_module("terp.core.app")
service = getattr(terp.core, "BaseService")
label = "bind request reader"
