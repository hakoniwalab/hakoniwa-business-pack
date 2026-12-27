# Two ECUs and a Raspberry Pi 4 with ROS 2 on one CAN bus

One Athrill process runs two RH850 electronic control units (ECUs) with TOPPERS/ATK2 and a Raspberry Pi 4 with Linux and ROS 2. ECU 1 sends a count with CAN identifier `0x002`. ECU 2 prints it. The Raspberry Pi publishes it on `/can0/ecu1/count` once the subscriber is ready.

[Japanese guide](../../docs/athrill-two-ecus-can-guide-ja.md) · [Demo recipe](../../recipes/examples/athrill-rh850-two-ecus-can.yaml) · [RH850 build only](../../recipes/examples/athrill-rh850-build.yaml)

From the Business Pack root on macOS or Linux, with Docker running:

```sh
python3 tools/recipe/athrill_two_ecus_can.py doctor
python3 tools/recipe.py configure --recipe recipes/examples/athrill-rh850-two-ecus-can.yaml
python3 tools/recipe/athrill_two_ecus_can.py fetch
python3 tools/recipe/athrill_two_ecus_can.py build
python3 tools/recipe/athrill_two_ecus_can.py run --runs 2
```

Look for `PASS: 2 runs, all the same`. Each `Run:` line gives the directory containing the console logs. The check compares the counts and logs. The transmission period still needs measurement.

For the optional rqt_graph display, connect a VNC viewer to `localhost:5987` during the run. The helper saves `graph.png` with the logs.

```sh
python3 tools/recipe/athrill_two_ecus_can.py build screen
python3 tools/recipe/athrill_two_ecus_can.py run --screen --real-time
```

The ECU generator uses a stand-in that accepts all content. For official AUTOSAR schema checks, see the guide before building.
