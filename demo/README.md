# The double-click demo for Windows

`start_demo.py` makes a fresh made-up clinic each time it starts, does the set-up for the 5-minute script (an allergy, an insurer, a claim
sent, tips closed), signs in by itself and opens the browser. It asks for one phone number and gives it to every made-up patient, so a
reminder can only reach the phone the presenter chose. It answers on 127.0.0.1 only.

- Run it from the code on any computer: `python demo/start_demo.py` (needs `requirements.txt`, and `tzdata` on Windows).
- Make the zip for a Windows computer with nothing installed: `python demo/build_windows.py --out dist`. It downloads Python for Windows
  from NuGet (the Python project's own package, checked against its hash) and the Windows builds of the libraries from PyPI.
- `tests/test_demo_start.py` walks the script from start to finish. If a page changes and the script no longer works, that test fails.

The demo is not a clinic set-up. For that, see `deploy/README.md`.
