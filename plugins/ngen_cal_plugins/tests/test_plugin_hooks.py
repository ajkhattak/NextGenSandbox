import importlib
import inspect
import pkgutil
import unittest

from ngen.cal import PROJECT_SLUG

import ngen_cal_plugins

HOOKIMPL_MARKER = f"{PROJECT_SLUG}_impl"


def plugin_hook_methods():
    """Yield (name, function) for every ngen-cal hook method on a plugin class."""
    for module_info in pkgutil.iter_modules(ngen_cal_plugins.__path__):
        module = importlib.import_module(f"ngen_cal_plugins.{module_info.name}")
        for class_name, cls in inspect.getmembers(module, inspect.isclass):
            if cls.__module__ != module.__name__:
                continue
            for name, attribute in vars(cls).items():
                if isinstance(attribute, (staticmethod, classmethod)):
                    continue
                if inspect.isfunction(attribute) and hasattr(attribute, HOOKIMPL_MARKER):
                    yield f"{module.__name__}.{class_name}.{name}", attribute


class TestPluginHookSignatures(unittest.TestCase):
    def test_finds_plugin_hook_methods(self):
        self.assertGreater(len(list(plugin_hook_methods())), 0)

    def test_hook_methods_take_self(self):
        # ngen-cal registers plugin classes as instances. A hook method without
        # `self` receives the plugin instance in its first argument instead of
        # the value ngen-cal passes, such as `exception` in ngen_cal_finish.
        for qualified_name, function in plugin_hook_methods():
            with self.subTest(hook=qualified_name):
                parameters = list(inspect.signature(function).parameters)
                self.assertTrue(parameters, f"{qualified_name} takes no arguments")
                self.assertEqual(parameters[0], "self")


if __name__ == "__main__":
    unittest.main()
