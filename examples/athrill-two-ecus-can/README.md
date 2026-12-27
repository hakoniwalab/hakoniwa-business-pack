# Two ECUs and a Raspberry Pi 4 with ROS 2 on one CAN bus

Two RH850 ECUs with ATK2 and a Raspberry Pi 4 with Linux and ROS 2 run in one process of Athrill, on one CAN bus.

| Machine | Sends | Receives |
|---|---|---|
| ECU 1 | a count, ID 0x002, every 0.5 s | nothing |
| ECU 2 | nothing | the count, and prints it |
| Raspberry Pi 4 | nothing | the count, and publishes it on ROS 2 |

```
/raspi4/can_receiver  -->  /can0/ecu1/count  -->  /raspi4/count_display
```

The ECU programs are those of `atk2-sc1/sample/HelloAutosarWithCom` in
[hakoniwa-ecu-multiplay](https://github.com/toppers/hakoniwa-ecu-multiplay) at commit ba5c874, unchanged. They are not
in this repository, and neither is any built program.

## Run

```sh
./run.sh <parts> out/1        # the consoles: ecu1.txt, ecu2.txt, linux.txt
./run.sh <parts> out/2
./check.py out/1 out/2        # the counts arrive in order, and both runs are the same
```

With rqt_graph on the screen of the Raspberry Pi, VNC port 5987 of this computer:

```sh
./picture.py out/3/linux.txt out/graph.png &    # saves the screen when the graph is there
SCREEN=1 ./run.sh <parts> out/3 45
```

ROS 2 needs some seconds to start, so it misses the first counts.

## Parts

`<parts>` is a directory with these files. The recipe that builds them is not there yet.

| File | What |
|---|---|
| `athrill3`, `athrill_device_bus.so`, `athrill-cpu-armv8a.so` | athrill-target-rh850f1x with the CAN bus, and the CPU module of athrill-target-armv8a |
| `ecu1.elf`, `ecu2.elf` | the ECU programs |
| `linux.elf`, `board.dtb` | made by `linux/build.sh` |
| `root.img` | for `SCREEN=1`: an ext4 image of Ubuntu 24.04 with ROS 2 Jazzy and rqt_graph |
