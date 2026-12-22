# Hardware-Box: hardware types, brands and 3D printing

## Hardware families
| Type | Includes | Examples |
|---|---|---|
| Compute | CPU, GPU, NPU, memory, storage | PC, edge AI, servers, robot brain |
| Embedded/control | MCU, SBC, PLC, FPGA, motor controller | Arduino, Raspberry Pi, ESP32 |
| Robotics/motion | Motors, servos, actuators, gearboxes, encoders | Robot joints, grippers, mobile bases |
| Sensors | Camera, LiDAR, radar, IMU, depth, force/torque | Mapping, navigation, safety |
| Power | Battery, BMS, power supply, DC-DC, charger | Robot power systems |
| Connectivity | Wi-Fi, Bluetooth, Ethernet, CAN, cellular, GNSS | Device networking |
| Electronics | ICs, passives, connectors, PCB, flex circuit | Electrical interconnect |
| Mechanical | Frame, chassis, bearings, fasteners, gears, enclosure | Structure and motion |
| Human interface | Display, touch, buttons, speakers, microphones | Operator controls |
| Manufacturing | 3D printer, CNC, laser cutter, pick-and-place | Prototyping and production |

A complete robot combines compute + control + sensing + power + motion + mechanical structure + software. A printed shell alone is not a robot.

## Major hardware brands and newer entrants
- **Compute/AI silicon:** Intel, AMD, NVIDIA, Qualcomm, Arm, NXP, STMicroelectronics, Texas Instruments, Microchip, Renesas, Infineon, Analog Devices, Broadcom; newer AI-chip companies include Tenstorrent, Cerebras, Groq, SambaNova, Hailo, Axelera AI, DEEPX, FuriosaAI, Rebellions, SiMa.ai and Blaize.
- **Boards/embedded:** Raspberry Pi, Arduino, Espressif, Seeed Studio, Adafruit, SparkFun, BeagleBoard, Radxa, Orange Pi, Khadas, LattePanda and Pine64.
- **Industrial robotics:** ABB, FANUC, KUKA, Yaskawa, Kawasaki Robotics, Mitsubishi Electric, Omron, Universal Robots, Epson Robots and Stäubli.
- **Humanoid/legged robotics:** Boston Dynamics, Agility Robotics, Figure AI, 1X, Unitree, Apptronik, Sanctuary AI, UBTECH, Fourier Intelligence, EngineAI, Booster Robotics, RobotEra, LimX Dynamics and NEURA Robotics.
- **Robot AI/autonomy:** Google DeepMind, NVIDIA, Physical Intelligence, Skild AI, Intrinsic, Amazon (including acquired Covariant technology) and Qualcomm Robotics.
- **Sensors:** Sony Semiconductor, onsemi, Bosch Sensortec, ST, Infineon, TDK InvenSense, Ouster, Hesai, RoboSense, SICK, Keyence, Basler and Luxonis.
- **Connectivity:** Espressif, Nordic Semiconductor, Quectel, u-blox, Murata and Telit Cinterion.
- **PCB services:** JLCPCB, PCBWay, Seeed Fusion, Aisler and Eurocircuits.
- **CAD/EDA:** Siemens, Dassault Systèmes, Autodesk, PTC, FreeCAD, KiCad and OpenSCAD.
- **Motion components:** THK, HIWIN, igus, Misumi, maxon, Harmonic Drive, Nabtesco, Oriental Motor and Faulhaber.

## 3D-printer brands
- **Desktop FDM/FFF:** Bambu Lab, Prusa Research, Creality, Anycubic, Elegoo, Flashforge, Qidi Tech, Sovol, Snapmaker and Ultimaker.
- **Professional polymer/resin:** Formlabs, Stratasys, 3D Systems, Carbon, Nexa3D (check current status), Raise3D, INTAMSYS, EOS, HP and Farsoon.
- **Metal additive:** EOS, Nikon SLM Solutions, Renishaw, TRUMPF, 3D Systems, Velo3D, AddUp, Meltio, Desktop Metal and Markforged. Check corporate status, product availability and regional service before procurement.
- **Emerging names to monitor:** Bambu Lab, Snapmaker, Elegoo, Qidi, Meltio, Velo3D, Xact Metal, Aconity3D, OpenAdditive, JuggerBot 3D, Titan Robotics and Re3D. “Emerging” means comparatively newer/fast-growing, not necessarily founded this year; track founding date and operating status separately.

## Seven additive-manufacturing families
| Process | How it works | Materials and typical uses |
|---|---|---|
| Material extrusion (FDM/FFF) | Heated nozzle lays filament | PLA, PETG, ABS, ASA, nylon, PC, TPU; enclosures, brackets, fixtures |
| Vat photopolymerization (SLA/DLP/LCD) | Light cures liquid resin | Fine detail, dental/jewellery models, smooth prototypes; post-cure needed |
| Powder bed fusion (SLS/SLM/DMLS/EBM) | Laser/electron beam fuses powder | Nylon and metals; functional parts, specialist equipment and post-processing |
| Material jetting | Droplets deposited and cured | Photopolymers/wax; detailed and multi-material models |
| Binder jetting | Liquid binder joins powder | Sand, metal, ceramics; metal parts need debinding and sintering |
| Directed energy deposition (DED) | Energy melts feedstock as deposited | Metal wire/powder; large builds and repair, often machined after |
| Sheet lamination | Sheets bonded and cut layer by layer | Paper, polymer, metal foil and composites |

## Can 3D printers build everything?
**No.** They can make many physical parts, but cannot independently manufacture a complete functioning computer or robot.
- **Often printable:** enclosures, panels, brackets, ducts, knobs, jigs, fixtures, gears, pulleys, grippers, robot covers, sensor mounts, moulds and some qualified metal parts.
- **Usually sourced separately:** CPUs, GPUs, memory chips, microcontrollers, motors, bearings, precision gearboxes, cameras, LiDAR, radar, IMUs, batteries, BMS, power electronics, displays, connectors and wiring harnesses.
A printed part is not automatically electrically functional, safe, certified, accurate or durable. Metal printing often requires heat treatment, machining and inspection. Resin printing requires washing, curing and safe handling.

## Example robot stack
1. Printed chassis, brackets and sensor mounts.
2. Purchased motors, wheels, gearboxes, drivers and encoders.
3. MCU such as ESP32/STM32; optional Raspberry Pi or NVIDIA Jetson for higher-level compute.
4. Camera, IMU and optional LiDAR/depth sensor.
5. Battery, BMS, fuse, regulators and emergency power isolation.
6. Firmware, motor control, localization, navigation and safety logic.
7. Load, thermal, electrical, stability, collision and emergency-stop validation.

## Catalogue rules
Record manufacturer, product, process, materials, build volume, accuracy claim and test conditions, supported formats, regional service, official source, source date and lifecycle status. For each part, record CAD revision, material, orientation, settings, post-processing, tolerances, test results and licence/authorization.

## References
- [EOS additive manufacturing guide](https://www.eos.info/content/blog/know-how/additive-manufacturing-process-guide)
- [HP 3D printing process guide](https://www.hp.com/us-en/printers/3d-printers/learning-center/3d-printing-process.html)
- [Loughborough University: seven AM categories](https://www.lboro.ac.uk/research/amrg/about/the7categoriesofadditivemanufacturing/)
- [America Makes adoption playbook](https://www.americamakes.us/wp-content/uploads/2025/02/AM_Adoption_Playbook_FINAL.pdf)