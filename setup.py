"""Builds the optional C++ core. If compilation fails, the pure-Python package still installs."""
from setuptools import setup
from setuptools.command.build_ext import build_ext

try:
    from pybind11.setup_helpers import Pybind11Extension
    ext_modules = [Pybind11Extension("edgecache._native", ["edgecache/_native.cpp"],
                                     cxx_std=17, extra_compile_args=["-O3"])]
except ImportError:  # pragma: no cover
    ext_modules = []


class OptionalBuildExt(build_ext):
    def run(self):
        try:
            super().run()
        except Exception as exc:  # pragma: no cover
            print(f"warning: native extension not built ({exc}); using pure Python")

    def build_extension(self, ext):
        try:
            super().build_extension(ext)
        except Exception as exc:  # pragma: no cover
            print(f"warning: failed to build {ext.name} ({exc}); using pure Python")


setup(ext_modules=ext_modules, cmdclass={"build_ext": OptionalBuildExt})
