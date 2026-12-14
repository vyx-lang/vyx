# DCI SDK plugins directory

The [DCI registry](../dci_plugin.py) imports Python files directly in this directory at CLI startup, in filename order. Files starting with `_` are skipped. A plugin runs as normal Python code during discovery. Only install plugins you trust.

Start with [example_hello.py](example_hello.py). From the repository root run the following commands.

```sh
python tools/dci/dci.py plugins --json
python tools/dci/dci.py hello --name SDK
```

Import exceptions are reported to standard error. Check the registered commands and adapters before relying on a plugin. The [extension guide](../EXTENDING.md) describes the `vyx_dci.commands`, `vyx_dci.adapters` and `vyx_dci.backends` entry-point groups and the installed `vyx-dci` command.
