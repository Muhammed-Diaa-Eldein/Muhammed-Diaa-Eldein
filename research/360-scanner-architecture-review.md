# Low-Cost 360° Virtual Tour Scanning System: Technical Research & Architecture Review

**Date:** 12 December 2026
**Scope:** A critical review of the proposed rig (Insta360 X6, Unitree L2 and Raspberry Pi 5), alternatives, power, mechanics, wiring, SLAM, calibration, cloud and web platform, with three priced configurations and a purchase roadmap.

---

## 0. How to read this document

**Confidence labels** (as requested):

* **[High]**: confirmed in official documentation or well-established engineering fact.
* **[Med]**: technically sound, but you must confirm it on your own hardware.
* **[Low]**: too little evidence. Treat it as a hypothesis.

**Price labels:**

* **(V)**: a price I found on an official store or a dated 2026 report.
* **(E)**: my estimate. 2026 prices for RAM and NAND flash are very unstable (see §7.6), and import duties and shipping can add 10–30% depending on your country.

**Research limitation, stated openly:** my research environment could not reach `unitree.com` or `oss-global-cdn.unitree.com` directly. The Unitree L2 figures below come from Unitree manual text indexed through mirrors (Manualslib, Reichelt's copy of the manual, Manuals+) and from Unitree's shop and GitHub pages. Before you buy, read the official manual ([L2 User Manual PDF](https://oss-global-cdn.unitree.com/static/Unitree%204D%20LiDAR%20L2%20User%20Manual.pdf)) and check the items marked "verify".

---

## 1. Executive Verdict

**Is the proposed system right?** The general idea is right. Several details are wrong or risky.

| Your assumption | Verdict |
|---|---|
| A 360° camera plus a cheap 3D LiDAR plus a small Linux recorder | **A sound architecture** for a "Dollhouse plus correctly placed panoramas" product. [High] |
| Unitree L2 as the LiDAR | **A reasonable choice for the budget, but it is the highest-risk component.** It is cheap ($419), has a built-in IMU, and has official Point-LIO support. However, the point rate is low (64k pts/s), independent indoor accuracy data is scarce, a published user test reports IMU drift, and its hemispherical FOV means it **cannot see the floor and the ceiling at the same time.** Buy it, but validate it first with Unitree's free sample data (§15). [Med] |
| Insta360 X6 | **Good image quality but not the best value.** The **X5** is about $190 cheaper, is officially supported by Matterport, which gives you a commercial fallback, and is good enough for HDR interiors shot from a tripod. Choose the X6 only if low-light quality is a selling point for you. [Med] |
| Raspberry Pi 5 8GB doing the processing | **The Pi 5 is the right recorder, but you should not process on it.** Recording 64k pts/s needs about 1–4 MB/s, which is trivial for a Pi. Final SLAM and reconstruction belong on your desktop now and in the cloud later. A **4GB** Pi is enough for recording. RAM prices tripled in 2026, so do not pay for 8GB you will not use. [High for recording; Med for on-device SLAM] |
| A 20,000 mAh power bank | **Enough for 2.5–3.5 h** at about 17 W average, **but not when you plug things in naively.** Most power banks cannot deliver 5V/5A to the Pi, and 12V output is optional in USB-PD, so many banks do not offer it. Use one fused PD trigger at 20 V feeding two buck converters (§4). [High] |
| Separate camera battery | **Fine.** The camera's battery handles a full apartment in photo mode. Carry one spare. [High] |
| Data sync by attaching both devices to one tripod | **Correct that this alone is not enough.** You don't need hardware sync either: detect the moments when the tripod stands still in the LiDAR trajectory and match them to photo timestamps (§10). [Med] |
| "Software will produce a Dollhouse" | **This is the biggest risk in the whole plan.** Open-source SLAM gives you a point cloud. Nothing open-source turns that into a clean, labelled Dollhouse reliably. Plan for a **semi-automatic floor-plan editor** (automatic wall and room proposals, then human correction) and procedural 3D extrusion. This is where your engineering time goes. [High] |

**What I would change:**
1. Swap X6 for **X5** (saves about $190; Matterport-compatible fallback) unless low light is a key requirement.
2. Choose the **Pi 5 4GB with NVMe** as a headless recorder, not a processor.
3. Use **one 20 V PD trigger, a fuse, a 12 V buck for the LiDAR and a 5 V/5 A buck for the Pi** instead of hoping the power bank supplies both voltages.
4. Treat **reconstruction software as the product**, not the hardware.
5. **Before you buy anything**, run Unitree's free L2 indoor rosbag through Point-LIO and GLIM on your desktop and prototype the floor-plan step. Cost: $0.
6. Seriously evaluate an **Apple RoomPlan path** (an iPhone Pro's LiDAR producing parametric rooms) as an alternative or complementary capture method. If you already own a LiDAR iPhone, test it first (§3.5).

---

## 2. Recommended Final Architecture

```
                    FIELD (offline)                              OFFICE / CLOUD
 ┌──────────────────────────────────────────────┐     ┌───────────────────────────────────┐
 │ Insta360 X5 (top of mast) ── microSD/internal │     │ Desktop PC (now) / cloud worker   │
 │        │ phone app trigger (Wi-Fi/BLE)        │     │  1. Ingest + checksum             │
 │ Unitree L2 ──Ethernet──► Raspberry Pi 5 4GB   │     │  2. SLAM (Point-LIO / GLIM)       │
 │        ▲ 12 V           │ NVMe SSD (ext4)     │ ──► │  3. Station detection + pano match│
 │        │                │ Wi-Fi AP → phone UI │     │  4. Floor-plan proposal + editor  │
 │   20V PD trigger ─ fuse ─ 12V buck / 5V buck  │     │  5. Procedural Dollhouse GLB      │
 │        ▲                                      │     │  6. Pano stitching/HDR → tiles    │
 │   USB-C PD power bank (≥65 W, ~70–100 Wh)     │     │  7. Publish → object storage+CDN  │
 └──────────────────────────────────────────────┘     └───────────────────────────────────┘
                                                                      │
                                                     Web viewer (Three.js) ◄── customers
```

**Software stack summary**

| Layer | Choice | License |
|---|---|---|
| OS on recorder | Ubuntu Server 24.04 LTS (arm64) for Pi 5 | — |
| Middleware | ROS 2 Jazzy (Tier-1 arm64 binaries on Ubuntu 24.04) | Apache-2.0 |
| LiDAR driver | Unitree [`unilidar_sdk2`](https://github.com/unitreerobotics/unilidar_sdk2) (ROS 2 package) | Check the repo's license |
| Raw capture | `tcpdump` pcap of all L2 UDP traffic, **plus** a `ros2 bag` (MCAP, zstd) | BSD / Apache |
| SLAM (offline) | Primary: **GLIM** (MIT). Baseline: **Point-LIO** (Unitree's [`point_lio_unilidar`](https://github.com/unitreerobotics/point_lio_unilidar)) | MIT / see §9.3 |
| Point-cloud processing | Open3D (MIT), PCL (BSD) | Permissive |
| Floor plan and rooms | Custom Python: gravity alignment, height slicing, line/plane fitting, room segmentation, web editor | Yours |
| Dollhouse output | glTF 2.0 / GLB with Meshopt or Draco compression | Open standard |
| Panoramas | Insta360 Studio (desktop) for stitching and HDR, then multi-resolution cube tiles | Insta360 free / your code |
| Viewer | **Three.js** (MIT) with your own tour logic; optionally Photo Sphere Viewer (MIT) for the pano view | Permissive |
| Hosting | Object storage with zero egress fees (e.g. Cloudflare R2) behind a CDN; Postgres; Stripe Billing | — |

---

## 3. Hardware Comparison

### 3.1 360° cameras

| Camera | Sensor | Still resolution | RAW / HDR | Open control | Price | Assessment |
|---|---|---|---|---|---|---|
| **Insta360 X6** ([product](https://www.insta360.com/product/insta360-x6), [specs](https://www.insta360.com/specs/x6)) | 2× 1/1.1" (square) | 120 MP 360° (15520×7760) | PureShot+RAW (DNG), HDR Photo mode ([manual](https://onlinemanual.insta360.com/x6/en-us/operating-tutorials/capture-preview/shooting-mode/shooting-modes-intro)) | Desktop camera SDK (apply for access), mobile SDKs | $699.99 at launch; $629.99 on Black Friday 2026 (V) ([RedShark](https://www.redsharknews.com/insta360-x6-launches-worldwide-8k-360-camera-confirmed-at-669.99), [DroneXL](https://dronexl.co/2026/11/25/insta360-black-friday-2026-deals-x6-first-price-cut/)) | Best image quality in the consumer class. Launched August 2026. **Not yet on Matterport's compatible list.** [Med] |
| **Insta360 X5** | 2× 1/1.28" | 72 MP | DNG; HDR modes | Same SDK family; **Matterport-supported** ([Matterport](https://matterport.com/en-gb/cameras/360-cameras)) | $549.99 list; about $440 during 2026 sales (V) ([Notebookcheck/Mac Observer](https://www.macobserver.com/deals/insta360-x5-deal-439/)) | **Best value.** It is a mature product, and a [real-estate photographer's review](https://blog.gothru.co/blog/hands-on-with-the-insta360-x5-a-real-estate-photographers-take-on-still-image-quality-and-workflow) found it good for stills. It clips more than the Z1 in rooms with bright windows ([Panoee](https://panoee.com/ricoh-theta-vs-insta360)). Bracketing and HDR from a tripod mitigate this. [Med] |
| **DJI Osmo 360** ([specs](https://www.dji.com/360/specs)) | 2× 1/1.1" (square) | 120 MP | — | Closed | About $400–550 (E). **US availability has been restricted.** | Strong hardware for the price ([Engadget notes "about $400" versus the X6's $700](https://www.engadget.com/2234775/insta360-x6-review/)). Weaker developer and integration ecosystem. Check availability in your country. [Low–Med] |
| **Ricoh Theta X** | 2× 1/2" | 60 MP (stitched in camera) | In-camera HDR | **Open Web API (OSC) plus USB API that works with `gphoto2` on Linux and Raspberry Pi** ([theta360.guide](https://community.theta360.guide/t/ricoh-theta-api-over-usb-cable-x-z1-sc2-v-s-sc-models/65)) | About $600 (E) | **Easiest to automate.** It outputs stitched JPEGs directly, but has smaller sensors and flatter HDR ([guide](https://bestutahrealestate.com/news/smart-home/best-360-camera-for-real-estate-virtual-tours-insta360-x5-vs-x4-vs-ricoh-theta-x-vs-theta-z1)). [Med] |
| **Ricoh Theta Z1** | 2× 1" | 23 MP | DNG, excellent dynamic range | Same open APIs | About $1,000–1,150 (E) ([Exibart](https://www.exibartstreet.com/?p=83262)) | Best dynamic range per shot and an industry standard for tours, but it costs too much and its resolution is low. Still receiving 2026 firmware ([Ricoh](https://support.ricoh360.com/news/2026-09-08)). [Med] |
| **Ricoh Theta A1** ([Ricoh US](https://us.ricoh-imaging.com/products/ricoh360-theta-a1)) | 2× 1/2" | — | — | Business package | $799.95 (V) | A rugged camera for construction and inspection. Poor value for property tours. |
| Insta360 X4 | 1/2" | 72 MP | — | — | Discounted | Too much low-light noise. Avoid for interiors. |

**Answers to your camera questions**

* *Is it suitable for professional tours?* Yes, **on a tripod using HDR or bracketed capture.** Handheld single exposures in dark rooms with bright windows look amateurish on any 1/1.28"–1/1.1" camera. [High]
* *Stitching:* Insta360 cameras save dual-fisheye `.insp` and `.dng` files. Stitching happens in Insta360 Studio on Windows or macOS, or in Insta360's Media SDK, for which you must apply. **This is a desktop step, not a Raspberry Pi step.** Stitching errors appear on objects closer than about 0.5–1 m to the camera, so keep the camera away from furniture. [High]
* *Remote control and triggering:* The phone app works over Wi-Fi or BLE. Insta360's [Desktop Camera SDK](https://insta360develop.github.io/Insta360-Developer_Docs/en/x/desktop/guide/) works over **USB only**, lists Linux x86_64 (Ubuntu 22.04) and ARM64 builds, requires an approved application, and needs the camera switched into "Android" USB mode ([SDK repo info](https://github.com/Insta360Develop/Desktop-CameraSDK-Cpp)). I could not confirm X6 support in the SDK. [Low]
* *Transfer to the Pi:* **Do not build your MVP on this.** Copy files from the camera's microSD card (or internal storage over USB) to your desktop at the office. The X6 also has 64 GB of internal storage (47 GB usable) and a microSD slot ([X6 manual](https://onlinemanual.insta360.com/x6/en-us/operating-tutorials/storage/fileformat)). [High]
* *Metadata:* EXIF capture time is reliable as long as you set the camera clock from the phone app. The IMU-based horizon data is used for levelling during stitching. GPS is useless indoors. [High]
* *Do you need larger sensors, RAW or interchangeable lenses?* A DSLR with a nodal head and stitching gives better quality, but it takes 3–5× longer per station and costs more. That is wrong for a scalable SaaS business. Use bracketing or HDR mode on an X5 or X6 instead. [High]

**Verdict: buy the Insta360 X5.** It is cheaper, has the most mature workflow, and lets you sell Matterport tours from day one while your own platform matures. Upgrade to the X6 later if customers notice low-light noise.

### 3.2 3D LiDAR

**Unitree L2: verified specifications** (from Unitree manual text and the shop page, through mirrors)

| Parameter | Value | Source / confidence |
|---|---|---|
| FOV | 360° × 90° by default. A "negative angle mode" extends it to 96°, with shorter range in the extra 6°. | Manual [High] |
| Effective point rate | 64,000 pts/s | Unitree page and manual [High] |
| Range | 0.05 m (blind zone) to 30 m at 90% reflectivity | Manual [High] |
| Accuracy | ±2 cm (manufacturer test conditions) | Manual [Med: no independent test found] |
| Power | **12 V DC, about 10 W at 25 °C. The supply requirement is "12V 1A".** | Manual ([Manualslib](https://www.manualslib.com/manual/3616985/Unitree-4d-Lidar-L2.html), [Reichelt PDF](https://cdn-reichelt.de/documents/datenblatt/C700/UNITREE4DLIDARL2USERMANUAL.pdf)) [High]. **No input voltage range is published, so treat it as 12 V nominal only.** |
| Power connector | **DC 3.5 × 1.35 mm barrel jack** | Manual [High]. Polarity: confirm on the label or the included adapter (assume centre-positive only after measuring). |
| Data | RJ45 Ethernet with UDP, plus a GH1.25 4-pin TTL UART | Manual [High] |
| Network defaults | LiDAR **192.168.1.62**, sends to **192.168.1.2**, from UDP port **6101** to port **6201**; mask 255.255.255.0, gateway 192.168.1.1 | Manual [High] |
| IMU | Built in | [High] (model and rate not confirmed) |
| Weight / size | 230 g; 75 × 75 × 65 mm | Manual [High] |
| Price | $419 at Unitree's shop | [Unitree shop](https://shop.unitree.com/products/unitree-4d-lidar-l2) (V) |
| Point density | Not uniform: **denser near the centre of the FOV, sparser at the edges** | Manual [High] |
| PoE | **None.** Power is separate. | [High] |

**Corrections to your assumptions:** your specifications were broadly right. The things to add: (a) there is no published input voltage range, so do not feed it anything other than regulated 12 V; (b) the connector is 3.5 × 1.35 mm, **not** the common 5.5 × 2.1 mm, so you need an adapter; (c) the FOV is a hemisphere, and that matters a lot (below); (d) 2 cm is a per-point ranging figure, and real map error after SLAM is usually larger (an estimated 2–5 cm on a good apartment scan). [Med]

**The hemisphere problem (critical, and missing from your plan).** A 360°×90° sensor sees *one* hemisphere, plus 6° in negative-angle mode.
* **Mounted upright** (dome up) at about 1.2 m, it sees the upper walls, the wall–ceiling junctions, door heads and the ceiling, **but almost no floor.** This is actually *good* for floor plans: upper walls are rarely blocked by furniture, and you can derive the floor height from the known mast height plus gravity from the IMU.
* **Mounted inverted**, it sees the floor, lower walls and furniture, but no ceiling.
* **My recommendation:** mount it upright, directly below the camera (§5). **Before you build the bracket, test both orientations in your first scan session**, because the right choice depends on how the L2's density pattern behaves in practice. [Med]

**Is the L2 genuinely a good choice?** It is the **only sub-$500 3D LiDAR with a built-in IMU and an official SLAM integration** ([Point-LIO for L1/L2](https://github.com/unitreerobotics/point_lio_unilidar), including sample indoor rosbags). It is also new and lightly tested by independent users. One public test is titled ["...Point-LIO ... Unitree L2 ... significant drift IMU"](https://www.youtube.com/watch?v=VnDH1-VbHmw) (I could not see the conditions), and community toolkits exist ([CherubelK/Lidar](https://github.com/CherubelK/Lidar), [markgol/l2lidar_node](https://awesome.ecosyste.ms/projects/github.com%2Fmarkgol%2Fl2lidar_node)). **It is a cheap sensor that moves the difficulty into software, but for a slow, walk-through indoor scan of an apartment its point rate is enough.** Validate it before you commit (§15). [Med]

**Alternatives**

| Sensor | Key specifications | Price | Why / why not |
|---|---|---|---|
| **Livox Mid-360** ([specs](https://www.livoxtech.com/mid-360/specs)) | 360° × (−7° to +52°), 200k pts/s, IMU, 9–27 V, 6.5 W, 265 g, IP67 | About **$979** list (V, [DroneXL](https://dronexl.co/2026/09/21/livox-mid-360l-lidar-half-point-rate-robots/)); it was cheaper before 2026 | The best-supported SLAM LiDAR (FAST-LIO, Point-LIO and GLIM all treat it as a reference sensor; [GLIM guide](https://github.com/koide3/glim/wiki/Sensor-setup-guide)). Its wide voltage input makes power simple. **It is over your LiDAR budget.** Its narrow downward FOV (−7°) also misses the floor. Look for a used unit at about $500–700 (E). |
| Livox Mid-360L | 100k pts/s, about −10° to +34° vertical | No price published | Watch for it. It may land in your budget. [Low] |
| Hesai JT16 | 360° × 187° "hyper-hemispherical", 16 channels | About $680–745 at resellers (V, [AiFitLab](https://aifitlab.com/products/hesai-jt16-lidar)) | Its 187° FOV sees floor *and* ceiling, which is very attractive indoors. **The SLAM ecosystem around it and its IMU details are unverified.** [Low] |
| Ouster OS0 / Hesai XT / RoboSense Helios | 32–128 channels | Several thousand dollars | Over budget. |
| Slamtec RPLIDAR (2D) | A single horizontal slice | About $100–300 (E) | 2D only. It gives a floor-plan slice at one height that furniture blocks. Not worth it when the L2 costs $419. |
| Depth cameras (Orbbec Femto Bolt, RealSense D4xx) | Range of a few metres, narrow FOV | About $300–500 (E) | Too short-range and narrow for whole apartments, and they need sweeping motions. Not recommended as the primary sensor. |
| **iPhone Pro LiDAR + Apple RoomPlan** | About 5 m range; outputs **parametric walls, doors, windows and furniture boxes**; multi-room merging since iOS 17 ([Apple docs](https://developer.apple.com/documentation/roomplan/scanning-the-rooms-of-a-single-structure.md), [WWDC23](https://developer.apple.com/videos/play/wwdc2023/10192/)) | $0 if you own one; a used 13/14/15 Pro costs about $350–600 (E) | See §3.5. |

### 3.3 Is a 3D LiDAR even the best solution?

There are three viable capture strategies for "Dollhouse plus positioned panoramas":

1. **3D LiDAR (L2) + 360 camera** (your plan): independent of lighting and texture, gives metric scale, has wide coverage, and works well in large commercial spaces. The cost: you must build the SLAM-to-floor-plan software. **Best for scaling to villas, offices and showrooms.**
2. **Phone LiDAR (RoomPlan) + 360 camera:** produces clean, parametric "dollhouse" geometry immediately, so almost no reconstruction R&D. Its limits: about 5 m range, weaker in large open spaces and on glass, requires native iOS development, and Apple controls the API. **This is the fastest route to a residential MVP.**
3. **Panoramas only** (structure-from-motion on 360 images, e.g. OpenSfM, which supports spherical cameras): no extra hardware. It fails on white walls and needs dense stations. Matterport's own 360-camera mode warns that its floor plans are less accurate ([Matterport](https://matterport.com/en-gb/cameras/360-cameras)). **Not good enough as a core product.**

**Recommendation:** build on **option 1** (it scales to commercial spaces and it is your differentiator). If you already own a LiDAR iPhone, run a **one-weekend RoomPlan test** as a benchmark and fallback for small apartments.

### 3.4 Compute

| Option | CPU / RAM | Interfaces | Power | Size | 2026 price | Fit |
|---|---|---|---|---|---|---|
| **Raspberry Pi 5 4GB** | 4× Cortex-A76 at 2.4 GHz | 1 GbE, 2× USB 3, PCIe x1 for NVMe, Wi-Fi 5 | About 3–6 W typical, up to about 10–12 W peak ([Pi whitepaper](https://pip-assets.raspberrypi.com/categories/685-app-notes-guides-whitepapers/documents/RP-009856-WP-1-USB%20Power%20delivery%20on%20Raspberry%20Pi%205.pdf), [Geerling](https://www.jeffgeerling.com/blog/2023/answering-some-questions-about-raspberry-pi-5/)) | Tiny | About $110 (E; prices rose several times in 2026: [Raspberry Pi](https://www.raspberrypi.com/news/more-memory-driven-price-rises/), [Phoronix](https://phoronix.com/news/raspberry-pi-2026-dram-pricing)) | **Recommended recorder.** [High] |
| Raspberry Pi 5 8GB | same | same | same | same | About $130–180 (E, sources conflict) | Only if you want on-device SLAM preview. |
| Compute Module 5 | same | Needs a carrier board | same | same | More than the Pi 5 plus a carrier | No benefit for you. |
| Jetson Orin Nano Super | 6× A78AE plus an Ampere GPU, 8 GB | GbE, USB 3, NVMe | 7–25 W; DC barrel input (verify the voltage) | Larger | $249 list ([NVIDIA](https://blogs.nvidia.com/?p=76556)); often out of stock or marked up | The GPU is useless for *recording*. It only helps with on-device neural work. **Avoid.** [High] |
| Intel N100/N150 mini PC | 4× E-core x86, 16 GB | 1–2× GbE, USB 3 | About 6–25 W | Larger | About $190 at launch; $375+ in late 2026 listings (V, [Newegg](https://www.newegg.com/p/3c6-06gk-00bm2)) | x86 compatibility is nice, but it costs more and draws more power. **Many models have internal AC supplies** (e.g. the Beelink EQ14: [CNX](https://www.cnx-software.com/2024/11/25/beelink-eq14-mini-pc-intel-n150-quad-core-twin-lake-processor-built-in-power-supply/)) and cannot run from a battery without an inverter. Only choose a model with **12 V DC input**. [Med] |
| Used office mini PC (Lenovo Tiny, HP Mini) | i5 8th gen and later | GbE | 10–35 W, 19–20 V input | Medium | About $100–200 used (E) | Good as a *processing* PC at home. Too power-hungry for the rig. |
| Your existing laptop | — | GbE (or a USB adapter) | Has its own battery (a built-in UPS) | Bulky | $0 | **Valid for Phase 1 testing:** run the L2 on a tether into a backpack laptop. Awkward for daily field work. |

**Can a Pi 5 run the L2 SDK and SLAM?**
* **The SDK and driver:** Unitree ships `unilidar_sdk2` with ROS 2 support. Community ARM64 users (including on Jetsons) indicate that it builds and runs on aarch64. **Confirm by building it on the Pi before you buy the rest of the kit.** [Med]
* **Point-LIO in real time on a Pi 5:** plausible. FAST-LIO2-class algorithms were designed to run on small ARM boards, and 64k pts/s is a light load. However, nobody has published a Pi 5 + L2 benchmark. [Med–Low]
* **The decision:** the Pi **records only**, and optionally runs a *downsampled preview* SLAM so that you can see coverage on your phone. **Final SLAM runs offline** on a desktop or in the cloud. You can then re-run improved algorithms on old raw data for free. [High]

### 3.5 About the RoomPlan alternative (in detail)

RoomPlan (iOS 16+, multi-room since iOS 17) outputs `CapturedStructure` objects containing walls, doors, windows, openings and furniture bounding boxes, and exports USDZ ([Apple docs](https://developer.apple.com/documentation/roomplan.md)). That is **already a Dollhouse**. You would write a small iOS app that:
1. Runs RoomPlan while you walk.
2. When you dock the phone on the tripod at each station, stores the ARKit pose. The phone sits at a fixed offset below the 360 camera.
3. Triggers the Insta360 through Insta360's mobile SDK.

Limitations: about 5 m range, no published accuracy figures, poor in large open commercial spaces, Apple-only, and developers report quirks with wall normals and multi-floor scans ([Apple forums](https://developer.apple.com/forums/tags/room-plan)). **Use it for small residential jobs or as a fallback, not as the core of a platform that also targets showrooms and offices.** [Med]

---

## 4. Power System

### 4.1 Loads (verified, or estimated with a stated basis)

| Load | Voltage | Typical | Peak | Source |
|---|---|---|---|---|
| Unitree L2 | 12 V | 10 W | Startup above typical; the 12 V 1 A rating gives a 12 W envelope | Manual [High]. The size of the peak is not specified. |
| Pi 5 (recording, Wi-Fi AP, Ethernet) | 5 V | 4–6 W (E) | About 10–12 W | Pi documents and measurements [Med] |
| NVMe SSD on the M.2 HAT | 3.3 V from the Pi's 5 V | 1.5–3 W while writing (E) | About 5 W | Typical NVMe figures [Med] |
| Regulator losses (about 90% efficient) | — | about 1.8 W | — | Pololu efficiency curves [Med] |
| **Total at the bank's output** | — | **about 17–20 W** | **about 28 W** | — |

### 4.2 From mAh to usable Wh

A "20,000 mAh" bank is rated at **cell voltage (3.6–3.85 V)**:
* Stored energy = 20 Ah × 3.6–3.7 V = **72–74 Wh**.
* PD boost conversion inside the bank (about 88–92%) plus the external bucks (about 90%) gives an end-to-end efficiency of **about 80%**. Usable ≈ **58–59 Wh**.
* Runtime at 17 W ≈ **3.4 h**; at 20 W ≈ **2.9 h**. Derate by 15–20% for an ageing or cold battery, giving **2.5–3.0 h of reliable runtime.** [High for the method; Med for the load figures]

**Required battery capacity (rated Wh at the cells).** Formula: Wh = (load W × hours) / 0.80 × 1.2 (margin).

| Session | At 17 W | At 20 W | Practical choice |
|---|---|---|---|
| 2 h | 51 Wh | 60 Wh | One 20,000 mAh bank (about 74 Wh) |
| 3 h | 77 Wh | 90 Wh | One 25,000–26,800 mAh bank (about 96–99 Wh, airline-legal) |
| 4 h | 102 Wh | 120 Wh | Two banks, swapped between scan sessions |
| 6 h | 153 Wh | 180 Wh | Two or three banks, or a 200–250 Wh power station (heavier) |

**Air travel rule:** keep each battery **under 100 Wh**, which needs no airline approval. That favours several ~99 Wh banks over one large station. [High]

### 4.3 Why naive "plug both into a power bank" fails

1. **The Pi 5 asks only for 5 V PD profiles.** It gets its full USB budget only if the source offers **5 V/5 A**, which very few power banks do. Otherwise it falls back to 3 A and limits its USB ports to **600 mA total** ([Pi PD whitepaper](https://pip-assets.raspberrypi.com/categories/685-app-notes-guides-whitepapers/documents/RP-009856-WP-1-USB%20Power%20delivery%20on%20Raspberry%20Pi%205.pdf)). A USB SSD on 600 mA can brown out mid-recording. [High]
2. **12 V is not a mandatory USB-PD voltage.** Under the USB-PD "Power Rules", sources must offer 5 V, then 9 V at more than 27 W, 15 V at more than 45 W, and 20 V at 60 W and above. **12 V is optional**, so a "12 V trigger cable" works only on banks that happen to offer it. [High]

### 4.4 Recommended power architecture (Design A: one bank, one cable, regulated rails)

```
 USB-C PD power bank (≥65 W, i.e. guaranteed 20 V PDO)
   │  USB-C cable (5 A e-marked or a 3 A PD trigger pigtail)
   ▼
 [PD trigger board/cable, set to 20 V]  ── outputs 20 V DC
   │
 [Inline blade fuse 3 A] ──►┬──► [12 V buck, ≥2 A] ── 3.5×1.35 mm plug ──► Unitree L2 (12 V 1 A)
                            │
                            └──► [Pololu D36V50F5: 5 V, 5.5 A] ── USB-C power pigtail ──► Raspberry Pi 5
                                                                   (EEPROM: PSU_MAX_CURRENT=5000)
 Insta360 X5: its own internal battery (plus one spare battery)
```

* **20 V input current:** about 20 W / 20 V ≈ 1 A, well within a 3 A trigger rating. A 3 A fuse protects the wiring, not the devices.
* **The Pi 5 rail:** the [Pololu D36V50F5](https://www.pololu.com/product/4091/specs) takes **5.5–50 V in and gives 5 V at 5.5 A continuous**, with reverse-voltage protection to 40 V. Set `PSU_MAX_CURRENT=5000` in the Pi bootloader EEPROM so that it does not try PD negotiation and enables full USB current ([Pi whitepaper](https://pip-assets.raspberrypi.com/categories/685-app-notes-guides-whitepapers/documents/RP-009856-WP-1-USB%20Power%20delivery%20on%20Raspberry%20Pi%205.pdf)). Feed it through a **USB-C power-only pigtail** with thick wire (20 AWG or heavier), not through the GPIO pins, which bypasses the board's input protection. [High for the specifications; Med for the build]
* **The L2 rail:** use a 12 V buck regulator rated at 2 A or more with 20 V input (e.g. Pololu's 12 V D36V28F12 or D36V50F12. **Check the current rating on the exact product page.**) [Med]
* **Why 20 V and not 12 V straight from the bank:** it works on *any* ≥60 W PD bank and gives you regulated 12.0 V regardless of how the bank behaves. [High]

**Design B: the zero-solder MVP alternative.** Use two power sources: (1) the bank's port 1 with a **12 V PD trigger cable** → a 5.5×2.1 to 3.5×1.35 adapter → the L2, *only after a USB-C tester confirms that the bank offers a 12 V PDO*; (2) the bank's port 2 → the Pi 5 at 5 V/3 A, with an **NVMe HAT** rather than a USB SSD, because the HAT draws from the Pi's 5 V rail and is not subject to the 600 mA USB limit. This is good enough for Phase 1.

**Verification tool (buy it):** a USB-C power meter that reads PDOs (e.g. the FNIRSI FNB58, about $30 (E)). Use it to confirm a bank's voltages before trusting it.

### 4.5 Battery models

| Product | Capacity | Notes | Price |
|---|---|---|---|
| [Anker Prime Power Bank 26K 300W (A110A)](https://www.anker.com/products/a110a-anker-prime-26k-300w-power-bank) | 26,250 mAh, **99.75 Wh**, 300 W total, 140 W per port, about 600 g | Airline-legal and far more power than needed. **Its exact PDO list (12 V or not) is unconfirmed, so Design A is safe.** | $229.99 (V) |
| Any reputable 20,000–25,000 mAh bank, ≥65 W, with 2× USB-C (Anker, UGREEN, Baseus, CUKTECH) | 72–96 Wh | Lower cost. ≥65 W guarantees a 20 V PDO. | About $45–90 (E) |
| 12 V Li-ion pack with DC output (e.g. the TalentCell 12 V series) | About 70–100 Wh | Native 12 V for the L2. Still needs a 5 V/5 A buck for the Pi. Less convenient to charge. | About $50–90 (E) [Low: verify the model specifications] |
| LiFePO4 12 V compact pack | Heavier per Wh | Safer chemistry, but **double the weight** for the same energy. Not worth it for a handheld rig. | — |
| 100–250 Wh power station | — | 2–3 kg and has an AC inverter you don't need. **Not recommended** for a carried rig. | — |

**One battery or two?** Use **one bank feeding both rails through Design A** for simplicity (one switch, one gauge), and carry a **second identical bank** for long jobs. Separate batteries do not add meaningful reliability. A single fused bus with regulated rails does. [Med]

### 4.6 Voltage drops, brownouts and LiDAR restarts

* **Pi brownout:** this can corrupt files. Mitigations: an ext4 journal; record into **rotating 1 GB segments** that are fsync'd on close; check `vcgencmd get_throttled` before each scan and log it during scans; mount with `commit=5`.
* **LiDAR restart mid-scan:** the IMU and SLAM state are lost and timestamps may reset. Detect a packet gap of more than 0.5 s, beep or flash an LED and show a warning on your phone, and **start a new session segment**. Merge segments offline by registering the point clouds.
* **Power-on sequence:** bank → (rails come up) → L2 spins up while the Pi boots. If the L2's inrush causes the bank to drop out, add a 470–1000 µF capacitor at the 12 V buck output, or stagger startup with a switch. [Med]
* **Safety:** fuse at the source; use polarised, latching connectors (XT30 on the internal bus); no exposed solder joints; strain relief; and never charge the bank while it is inside a closed enclosure.

### 4.7 Exact power bill of materials (Design A)

| Item | Specification | Price |
|---|---|---|
| PD trigger (USB-C in, fixed 20 V out, ≥3 A, screw terminals or XT30) | Must state "20 V fixed" | $5–12 (E) |
| Inline blade fuse holder + 3 A fuses | 18 AWG | $5 (E) |
| Pololu D36V50F5 (5 V 5.5 A) | [specs](https://www.pololu.com/product/4091/specs) | about $25 (E) |
| Pololu 12 V buck ≥2 A (D36V28F12 or D36V50F12) | Verify the current rating | about $20–25 (E) |
| USB-C male power pigtail (5 V, 20 AWG) | Power-only, into the Pi 5 | $5 (E) |
| DC 3.5×1.35 mm male pigtail | To the L2; **verify polarity with a multimeter against the supplied adapter** | $3 (E) |
| XT30 connector pairs; 18 AWG silicone wire; heat-shrink | — | $10 (E) |
| Small ABS or 3D-printed box for the bucks | Ventilated | $8 (E) |
| USB-C PD tester | Verifies PDOs | about $30 (E) |

---

## 5. Physical Rig Design

### 5.1 Layout (vertical stack, coaxial)

```
            ┌───────────┐
            │ Insta360  │  ◄─ lens centre ≈ 1.45–1.55 m above floor (real-estate standard)
            │    X5     │
            └─────┬─────┘
                  │ 1/4"-20 thin extension rod, 20–25 cm (thin = small nadir/zenith footprint)
            ┌─────┴─────┐
            │ Unitree L2│  ◄─ dome UP, about 1.25 m; held by its BASE mounting holes only
            │  (dome ↑) │     on an aluminium plate with an anti-rotation pin
            └─────┬─────┘
          ╔═══════╧═══════╗  ◄─ L-plate / clamp to the mast (keyed so yaw never changes)
          ║  mast / stand ║
          ║   centre pole ║─── Pi 5 + NVMe in a vented case, strapped at ~0.8 m
          ║               ║─── power box (trigger + fuse + bucks), ~0.6 m
          ║               ║─── power bank in a pouch, LOW at ~0.3–0.4 m (low centre of gravity)
          ╚═══╦═══╦═══╦═══╝
             /    |    \     ◄─ light-stand / tripod legs, footprint ≤ 60 cm, ≥ 3 kg payload
```

### 5.2 Design rationale

* **Camera on top:** the pano must not contain the rig, so everything sits inside the camera's nadir blind cone, which you will patch with a logo anyway. A thin rod keeps the L2 visually small in the nadir. [High]
* **L2 directly below, coaxial:** the vertical offset becomes pure translation (about 20–30 cm in z), so the extrinsic calibration is simple. Each panorama's (x, y) equals the L2's (x, y) plus a tiny lateral offset. [High]
* **Field-of-view interaction:** in its upright hemisphere the L2 will see the rod and camera above it as a small cone of self-hits within about 0.4 m. **Remove them with a radius or box crop filter.** The camera sees the L2 below it in its nadir. Neither device blocks the other's useful field of view. [High]
* **Separation:** 20–25 cm. Closer puts the L2 bigger in the camera's nadir; further makes the mast top-heavy.
* **Mounting the L2:** use **only its base mounting holes** on a flat plate, as the manual's installation section prescribes. Read its "installation precautions" for screw size and depth before drilling (I could not read the exact hole specification). **Never clamp the housing or the dome.** [High]
* **Rigidity:** the yaw between camera and LiDAR must **never change** between calibration and use. Use keyed plates (an anti-twist pin or two screws), thread locker on camera screws, and mark alignment lines with paint.
* **Tripod:** a **compact aluminium light stand or a 360-tour tripod** with a small leg footprint (so it is unobtrusive in the panorama) and a load rating of 3 kg or more. A photo tripod with a centre column and a large head adds a visible head and wobble. A monopod with small feet is too unstable while you leave the room. [Med]
* **Brackets:** for the prototype use 3D-printed PETG or ASA plates (avoid PLA: it creeps in heat, e.g. inside a car). For production, switch to a CNC or laser-cut 3–4 mm 6061 aluminium plate.
* **Transport:** a hard case with foam (camera, L2 and power box); keep the stand in a bag. Leave the L2's bracket attached so calibration survives transport.

### 5.3 Mounting bill of materials

| Item | Price |
|---|---|
| Compact light stand or 360 tripod (aluminium, ≥3 kg, 5/8" or 1/4" top) | $40–90 (E) |
| Thin 1/4"-20 extension rod 20–30 cm (an Insta360 or third-party "invisible" rod segment) | $15–25 (E) |
| L2 mounting plate (3D-printed or aluminium) with 1/4"-20 or 3/8" mast interface | $10–40 (E) |
| Pole clamps (SmallRig-type super clamp or 25–35 mm pole clamp) ×2 | $20–40 (E) |
| Velcro straps, cable clips, spiral wrap | $10 (E) |
| Hard case with foam | $40–90 (E) |

### 5.4 Calibration (camera ↔ LiDAR)

1. **Mechanical (enough for an MVP):** measure the vertical offset (lens centre to L2 optical centre) with calipers. The lateral offset is about 0. The yaw offset is fixed by the keyed mount. [High]
2. **Yaw refinement (once per rig build):** in one room, project the LiDAR cloud into the equirectangular pano using the current extrinsics, then adjust yaw (and optionally roll and pitch) until wall edges and door frames line up. A 1° yaw error gives a 5 cm misalignment at 3 m, which is visible. Targetless tools such as koide3's [`direct_visual_lidar_calibration`](https://github.com/koide3/direct_visual_lidar_calibration) support omnidirectional cameras. Check its license and whether it accepts equirectangular input. [Med]
3. **Store the extrinsics as a versioned "rig profile"** (rig_id, date, translation, rotation). Every scan references the rig profile it used.

---

## 6. Complete Wiring Diagram

```
POWER (solid)                    DATA (dashed)                   INTERNET (dotted)

[Power bank]==USB-C==[20V PD trigger]==[3A fuse]==+==[12V buck]==3.5×1.35 DC==[Unitree L2]
                                                  |                               ┊ RJ45 Cat6 0.5 m
                                                  +==[5V 5.5A buck]==USB-C==[Raspberry Pi 5]┊
                                                                                │  └┄┄eth0 (192.168.1.2/24)
                                                                                │ PCIe FFC
                                                                         [M.2 HAT + NVMe SSD]
                                                                                ⋮ wlan0
                                                       Field: Pi = Wi-Fi AP ⋯⋯ [your phone: status page]
                                                       Home:  Pi joins home Wi-Fi ⋯⋯ [router] ⋯⋯ internet / desktop
[Insta360 X5] ── own battery; ⋯ Wi-Fi/BLE ⋯ [phone app trigger]; microSD → desktop card reader (office)
(optional) Pi 5 RTC battery on the J5 header → keeps time offline
```

### 6.1 Connection table

| From | To | Cable / interface | Power | Purpose | Type | Always connected? |
|---|---|---|---|---|---|---|
| Power bank | PD trigger | USB-C to USB-C (≥3 A) | 20 V, about 1 A | Main supply | Power | During the scan |
| PD trigger | Fuse → bus | 18 AWG, XT30 | 20 V | Protected bus | Power | Permanently wired |
| Bus | 12 V buck → L2 | 3.5×1.35 mm barrel, centre polarity **verified** | 12 V, ≤1 A | LiDAR | Power | During the scan |
| Bus | 5 V buck → Pi 5 | USB-C power pigtail | 5 V, ≤5 A | Computer | Power | During the scan |
| L2 RJ45 | Pi 5 Ethernet | Cat5e/6 patch, 0.3–0.5 m (flat, flexible) | — | UDP point cloud and IMU | Data | During the scan |
| Pi 5 PCIe | NVMe | M.2 HAT+ ribbon | from the Pi | Recording | Data and power | Always |
| Pi 5 Wi-Fi | Phone | Wi-Fi (Pi in AP mode) | — | Monitoring and control | Data | Optional |
| Phone | Insta360 | Wi-Fi/BLE (Insta360 app) | — | Remote shutter | Data | Optional |
| Insta360 microSD | Desktop card reader | USB 3 reader | — | Photo offload | Data | After the scan |
| Pi 5 Wi-Fi | Home router | Wi-Fi | — | Sync and upload | Internet | After the scan |
| Bracket parts | Mast | Clamps, 1/4"-20 screws | — | Rigid geometry | Mechanical | Always |

### 6.2 Your 13 wiring questions, answered

1. **L2 to Pi directly?** Yes. The Pi 5's gigabit port auto-negotiates and handles crossover, so no switch is needed. Give the Pi's `eth0` the static address **192.168.1.2/24**, because the L2 sends to 192.168.1.2:6201 by default. [High]
2. **Power over Ethernet?** No. The L2 needs **separate 12 V DC**. [High]
3. **Ethernet switch?** No, unless you add a second Ethernet device. [High]
4. **Ethernet for the LiDAR plus Wi-Fi for internet at the same time?** Yes. **Watch for a subnet collision:** many home routers also use **192.168.1.0/24**. If yours does, either change the L2's IP and destination address with the SDK's configuration functions (**verify that the SDK exposes them**), or change your home LAN subnet, or use a specific route for `eth0` with no default gateway on it. [High that the risk exists; Med for the fix]
5. **Camera directly to the Pi?** Possible for Ricoh Theta (gphoto2) and only through an approved SDK for Insta360. **Not recommended for an MVP.** [Med]
6. **Is the microSD reader most reliable?** Yes, for Insta360. Copy at the office. [High]
7. **SSD directly or through a hub?** Use **NVMe on the M.2 HAT** (no USB, no hub). If you use a USB SSD, the Pi needs a 5 A budget (Design A) or a powered hub. [High]
8. **Interface board for the LiDAR?** Not for Ethernet. The UART (GH1.25) is an alternative low-bandwidth interface you don't need. Check the box contents. [Med]
9. **Cables:** see §6.1 and §4.7.
10. **Never connect directly to the Pi:** the L2's power (12 V on any Pi pin destroys it); USB SSDs without a 5 A budget; anything that back-feeds 5 V into the Pi's USB ports.
11. **Fully offline?** Yes. Nothing in the scan needs internet. Add the Pi 5 RTC battery so that timestamps stay correct offline. [High]
12. **Continuously connected during the scan:** power to the L2 and Pi, and Ethernet from L2 to Pi.
13. **Only after the scan:** the camera storage, internet and your desktop.

---

## 7. Computing and Storage

### 7.1 Data rates (estimates; measure them on your first test)

* L2 raw UDP: 64k pts/s × about 12–20 bytes per point including headers ≈ **0.8–1.3 MB/s ≈ 3–5 GB/h** (E).
* ROS 2 bag of `PointCloud2` (x, y, z, intensity, time, ring as float32, about 24–32 B per point) ≈ **1.5–2 MB/s ≈ 5.5–7.5 GB/h** (E). MCAP with zstd compression typically reduces this by 30–50%.
* IMU: negligible (under 0.1 MB/s).
* **Recording both pcap and bag ≈ 8–12 GB/h.** The required sustained write speed is about **4 MB/s**, which is trivial even for microSD. **The SSD is there for reliability and endurance, not speed.** [Med]

### 7.2 Panorama sizes (estimates)

| Format | Per station |
|---|---|
| Insta360 `.insp` / JPEG (72–120 MP) | 15–40 MB |
| DNG RAW (two lenses) | 60–150 MB |
| HDR bracket set (3–7 exposures) | 100–500 MB with RAW |

### 7.3 Storage per job

| Property | Scan time | Stations | LiDAR | Photos (JPEG+DNG) | Total |
|---|---|---|---|---|---|
| Studio / small apartment | 20–30 min | 8–12 | 3–6 GB | 1–2 GB | **5–8 GB** |
| Medium apartment (100–150 m²) | 40–60 min | 15–25 | 6–12 GB | 2–4 GB | **8–16 GB** |
| Villa (300–500 m²) | 1.5–2.5 h | 40–70 | 12–30 GB | 5–12 GB | **20–40 GB** |
| Hotel (many rooms, or sampled rooms plus public areas) | 3–5 h | 60–150 | 25–60 GB | 8–25 GB | **35–85 GB** |
| Large commercial | 2–4 h | 40–100 | 20–50 GB | 6–15 GB | **25–65 GB** |

**Is 512 GB enough on the rig?** Yes. That is 30+ apartments or about 10 villas between offloads. **1 TB is comfortable but unnecessary** if you offload after every job, and NAND prices tripled in 2026 ([Notebookcheck](https://www.notebookcheck.net/SSD-prices-explode-by-303-in-a-year-as-AI-fuels-NAND-flash-shortage.1433261.0.html)). Spend storage money on the **home archive** (two copies) and the cloud instead.

### 7.4 Recording format, so that nothing is lost

Record **all** of the following in each session folder:

1. **`lidar_raw_NNN.pcap`**: `tcpdump -i eth0 -B 65536 -C 1000 -w ... host 192.168.1.62` captures **all** UDP from the LiDAR (point and IMU packets, every port), with host receive timestamps. This is the ground truth: any future parser or driver can re-read it, and `tcpreplay` can replay it into the official SDK on a desktop. [High]
2. **`ros2 bag` (MCAP, zstd, split every 1 GB)** of the SDK's point cloud and IMU topics, for immediate use with ROS SLAM tools.
3. **`session.json`**: L2 serial and firmware, SDK version, work mode (FOV mode, 3D/2D, rotation speed), rig_id with extrinsics version, Pi clock source (RTC/NTP), timezone, operator, property ID and floor.
4. **`stations.csv`**: optional button or phone-UI presses (station ID, Pi timestamp, note).
5. **Health logs**: `tcpdump` dropped-packet statistics, `vcgencmd get_throttled`, temperatures, `dmesg`, free space.
6. **`MANIFEST.sha256`**: checksums of every file, generated when the scan stops.

**Preventing packet loss:** raise `net.core.rmem_max` and `rmem_default` to about 32 MB; use the `-B` buffer in tcpdump; fit the Pi's Active Cooler; avoid running heavy SLAM at the same time; **always check the "dropped by kernel" counter**. [High]

**Filesystem:** use **ext4** on the NVMe (journaled, robust to power loss). Don't use exFAT for live recording. Move data over the network rather than by unplugging drives.

### 7.5 SSD choices

| Option | Notes | Price |
|---|---|---|
| **NVMe 2230/2242 or 2280 (256–512 GB) + Raspberry Pi M.2 HAT+**, or the official Raspberry Pi SSD kit | No USB power issues; about 400+ MB/s on Pi 5 PCIe; one fewer cable | HAT about $12 (E); 512 GB NVMe about $60–120 (E, volatile) |
| Samsung T7 / T9 / Crucial X9 portable USB SSD | Good for desktop backups; on the Pi it needs a 5 A budget | T7 1 TB: $220–288 in 2026 listings (V, [CreativeBloq](https://creativebloq.com/tech/beat-the-memory-crisis-with-24-percent-off-on-one-of-the-best-rated-portable-ssds)); T9 1 TB about $179 on sale (V, [Gizmodo](https://gizmodo.com/ai-is-driving-storage-prices-up-samsung-t9-1tb-at-2000mb-s-just-hit-its-best-price-since-the-crisis-started-2000776643)) |
| High-endurance microSD (64–256 GB) | **Boot disk**, and an acceptable *Phase 1* recording disk | $15–40 (E) |

**Endurance:** at about 10 GB per job × 300 jobs a year ≈ 3 TB written per year. That is far below any NVMe's TBW rating.

### 7.6 2026 market warning

RAM and NAND prices rose sharply in 2026. The Pi 5 16GB rose to **$385** ([TechRadar](https://www.techradar.com/pro/raspberry-pi-5-price-hike-means-the-16gb-model-now-costs-three-times-what-it-did-at-launch-and-of-course-the-global-ram-shortage-is-to-blame)), and SSD contract prices roughly tripled. **Buy the smallest RAM and storage that does the job**; record only, and process elsewhere.

---

## 8. Internet and Networking

### 8.1 At the property (offline by design)

* Nothing needs internet. [High]
* **The Pi runs its own Wi-Fi access point** (NetworkManager hotspot, WPA2, fixed SSID). Your phone joins it and opens `http://10.42.0.1:8080`, a small status page served by the Pi showing packets per second, drop count, disk free, temperature, battery voltage, a downsampled top-down coverage view, Start/Stop and a "Station" button.
* **Alternatives:** the Pi joins your phone's hotspot, which gives you internet on the phone at the same time but fails if your phone loses hotspot mode. **A 4G/5G router is unnecessary.**

### 8.2 At home or the office

1. The Pi powers up on the bench supply (official 27 W supply) and **joins your home Wi-Fi automatically** (saved NetworkManager profile with a lower priority than the hotspot profile). No monitor is needed: everything is headless over SSH.
2. A systemd **sync service** detects LAN or internet:
   * **First, the LAN to your desktop:** `rsync -a --partial --append-verify` to a NAS or desktop share. This is fast and resumable.
   * **Then, optionally, the cloud:** `rclone copy` to an S3-compatible bucket (R2, B2, S3) using **1 GB segment files**, so an interrupted upload loses at most one segment. Use rclone's `--checksum` and multipart uploads. Enable rclone `crypt` if contracts require client-side encryption; TLS and server-side encryption are the minimum.
3. A session is marked "uploaded" **only after the checksum manifest verifies remotely**. Delete local data only after **two verified copies** exist.
4. **Remote access:** **Tailscale** (WireGuard-based) on both the Pi and the desktop lets you SSH or rsync from anywhere without port forwarding.

**rsync vs SFTP vs Syncthing vs rclone:** use **rsync** for LAN and **rclone** for object storage. Syncthing suits bidirectional folder sync, but for one-way, immutable, checksum-gated archives it is more moving parts than you need.

**Should you remove the SSD and plug it into your PC?** No. Network copying preserves the ext4 filesystem (Windows cannot read ext4 natively), avoids connector wear and is scriptable.

**Should you process on the desktop?** Yes, for now (§11).

### 8.3 Managing projects

Use a folder per job, `YYYYMMDD_<client>_<property>_<floor>/{lidar,photos,meta,derived}`, plus a small SQLite or Postgres job table (status: captured → synced → processed → QA → published).

---

## 9. SLAM and Reconstruction

### 9.1 Candidate comparison

| Algorithm | Inputs | Loop closure | ARM64 | Fit for the L2 | License | Commercial SaaS use |
|---|---|---|---|---|---|---|
| **Point-LIO** (Unitree port: [`point_lio_unilidar`](https://github.com/unitreerobotics/point_lio_unilidar), ROS 1; ROS 2 community ports such as [dfloreaa/point_lio_ros2](https://gh.r-mj.com/dfloreaa/point_lio_ros2)) | LiDAR + IMU | **No** (odometry only) | Yes | **Official L2 support, L2 launch file, sample L2 indoor bags** [High] | Upstream license is unclear: one branch is BSD-3, a mirror says GPL-2.0 ([Intel docs](https://docs.openedgeplatform.intel.com/dev/_sources/edge-ai-suites/robotics-ai-suite/software_references/humanoid/sample_pipelines/point_lio_demo.md.txt)). **Read the LICENSE on the exact branch.** [Low] | Running GPL software only on your own servers is generally not "distribution". **Get legal advice.** |
| **FAST-LIO2** | LiDAR + IMU | No | Yes | Works with generic `PointCloud2` that has per-point time. L2 support comes through community forks. [Med] | **GPL-2.0** (README says to contact the authors for commercial use) [Med] | Same GPL caveat, plus the authors' commercial note. |
| **GLIM** ([repo](https://github.com/koide3/glim)) | LiDAR + IMU (or LiDAR only) | **Yes** (global factor-graph optimisation) | Yes; CPU mode runs even on a Pi; GPU mode is more accurate | Generic `PointCloud2` + IMU; **an L2 config must be tuned** [Med] | **MIT** [High] | **Yes, permissive.** |
| LIO-SAM | LiDAR + **9-axis IMU** + ring field | Yes | Yes | Poor fit: expects a spinning multi-beam LiDAR and a 9-axis IMU [Med] | BSD-3 | Yes |
| Cartographer (3D) | LiDAR + IMU | Yes | Yes | Weakly maintained; hard to tune [Med] | Apache-2.0 | Yes |
| KISS-ICP | LiDAR only | No | Yes | A simple baseline; the L2's slow sweeping pattern without IMU deskewing may struggle [Med] | MIT | Yes |
| RTAB-Map | LiDAR + camera | Yes | Yes | Better suited to RGB-D [Med] | BSD-3 | Yes |
| Unitree's official SLAM app | — | — | — | Unitree advertises mapping with Point-LIO; I found no standalone commercial SLAM product with a license | — | — |
| Open3D / PCL | Processing libraries | — | Yes | Filtering, registration, plane fitting, meshing | MIT / BSD | Yes |

A third-party benchmark on a Livox Mid-360 reported **GLIM (GPU) at about 0.04 m APE versus FAST-LIO2 at about 0.11 m** in a VICON-tracked indoor test ([ROS Discourse](https://discourse.openrobotics.org/t/slam-benchmark-on-livox-mid-360-public-dataset-our-own-uav-flight-data-kiss-icp-dlio-fast-lio2-glim/57912)). This is one user's self-report. [Low–Med]

### 9.2 Recommendation

* **Baseline: Point-LIO (Unitree's L2 port).** It is the shortest path to a first working map. [High]
* **Production: GLIM**, for loop closure (revisiting rooms) and an MIT license. Feed it the same bags, and tune it using its [sensor setup guide](https://github.com/koide3/glim/wiki/Sensor-setup-guide). [Med]
* **Answers:**
  1. Most suitable for the L2: Point-LIO now; GLIM as the target.
  2. Accurate indoor point cloud: yes, about 2–5 cm for an apartment walked carefully. [Med]
  3. Trajectory: yes. Both output a time-stamped 6-DoF pose stream, which is what places your panoramas.
  4. Loops and revisits: Point-LIO and FAST-LIO **do not close loops**, so drift accumulates. GLIM closes them. For an apartment, drift over a 30–60 m walk is usually small; for villas and hotels you need loop closure. [Med]
  5. Long corridors and similar rooms: corridors are the classic LiDAR degeneracy, where there is nothing to constrain motion along the corridor. The IMU helps for short spans. **Mitigation:** walk corridors slowly, include doorways and side rooms, and avoid stopping in the middle of featureless corridors. Similar rooms can cause false loop closures; GLIM's geometric verification helps, and a manual check is needed. [Med]
  6. Walls, floors, doors and room boundaries: walls and ceilings are reliable from the point cloud. Doors appear as gaps in wall bands. Room boundaries need algorithmic proposals plus correction.
  7. Automatic room separation: **partly.** Classic methods (morphological or Voronoi segmentation on a 2D occupancy map, like `ipa_room_segmentation`) work on simple layouts and fail on open-plan spaces. Treat their output as a *proposal*. [Med]
  8. Noise removal: crop self-points, apply statistical outlier removal and voxel downsampling (Open3D), remove dynamic points (people), remove mirror "phantom rooms" behind reflective planes, and use intensity filtering for glass.
  9. Simplified model: see the pipeline below.
  10. Automatic Dollhouse: **semi-automatically.** Plan for 15–45 min of human correction per property at first, dropping as the tools improve. [High]

### 9.3 Recommended pipeline (raw packets to Dollhouse)

```
1. INGEST      pcap/bag → verify checksums, drop stats, time continuity
2. SLAM        GLIM (or Point-LIO) → trajectory.tum + map.pcd (deskewed, 1–2 cm voxels)
3. CLEAN       crop rig self-hits; SOR; dynamic-object removal; mirror/glass review
4. ALIGN       gravity from IMU → Z up; dominant wall directions → "Manhattan" yaw (rotate so walls ∥ axes)
5. LEVELS      histogram of Z → floor(s)/ceiling heights (for an upright L2: floor = mast height - sensor height)
6. FLOOR PLAN  per level: slice a wall band (e.g. 1.6–2.2 m for an upright L2) → 2D density image →
               RANSAC/Hough line segments → snap to dominant angles → merge collinear → wall graph
7. OPENINGS    gaps in wall band above 2.0 m and below the door head → doors; returns beyond wall plane → windows/glass (manual)
8. ROOMS       closed polygons from the wall graph + room segmentation proposal → human edits in a web editor
               (move/split/merge walls, label rooms "Kitchen", "Bedroom 1"…)
9. STATIONS    detect stationary intervals in the trajectory (speed < 2 cm/s for > 8 s) → match to photos (§10)
10. GEOMETRY   procedural extrusion: floor slabs, walls with thickness (e.g. 10–15 cm), door/window cut-outs,
               cut-away ceiling; materials: neutral (MVP) → textures projected from panoramas (v2)
11. EXPORT     GLB (meshopt/Draco), tour.json (rooms, labels, stations, yaw, links), 2D floor plan SVG/PDF with dimensions
12. PANOS      Insta360 Studio export (HDR) → equirect master → cube faces → multi-resolution tiles (AVIF/WebP + JPEG fallback)
13. QA/PUBLISH automated checks + human review → CDN
```

**Comparison of approaches for the customer-facing model**

| Approach | Looks | Size on the web | Automation | Verdict |
|---|---|---|---|---|
| Direct point-cloud rendering | Technical and noisy | Large | Easy | Internal QA only |
| Poisson or TSDF mesh from LiDAR | Blobby without colour; the L2 is sparse | Medium | Easy | Not attractive enough |
| **Floor plan → procedural extrusion** | **Clean "architectural" dollhouse** | **Tiny (<1–3 MB)** | Semi-automatic | **The MVP choice** |
| Extrusion + pano-projected textures | Close to Matterport's look | 3–10 MB | Semi-automatic | **v2** |
| Gaussian splatting from 360 video and photos | Photoreal | Large | GPU-heavy | Research and v3. The original 3DGS code is non-commercial; use **gsplat** (Apache-2.0) instead. [Med] |

The floor plan is **also a separate product** (a 2D plan with dimensions), which is easy to sell.

---

## 10. Camera–LiDAR Synchronisation and Panorama Placement

**What you actually need:** each panorama's position (x, y, z) and heading (yaw) in the map, accurate to about 5 cm and 1°. You do **not** need microsecond sync, because the camera stands still while it captures.

**Recommended method: stationary-interval matching** [Med]
1. Operating rule: at each station, the rig stands **completely still for at least 10 s** while the camera captures, and the operator steps out of view.
2. Offline: detect stationary intervals in the SLAM trajectory (low velocity, low angular rate, and the IMU near pure gravity).
3. Order the intervals by time and order the photos by EXIF time, then match them in sequence. Use the clock offset (below) to confirm. Mismatched counts flag operator errors.
4. Pano pose = the mean trajectory pose during the interval × the calibrated extrinsics.
5. Pano yaw: compose the LiDAR's yaw with the fixed camera–LiDAR yaw from calibration. Insta360's in-camera horizon levelling handles roll and pitch. **Confirm that it does not alter yaw**, or disable direction lock. [Med]

**Clock offset trick:** at the start of each session, photograph the Pi's status page (showing a large clock) with the 360 camera. The difference between the EXIF time and the displayed time is the camera clock offset. [High]

**Hardware sync (PTP, PPS, trigger lines):** consumer 360 cameras have no trigger input. **Not needed.** [High]

**GPS:** useless indoors. **Visual localisation** (registering panoramas to the cloud through features) is a good automatic *refinement* step for v2. **Manual station logging** (pressing "Station P07" on the phone page) is an excellent MVP backup that costs nothing to implement. Use **both** stationary detection and button presses.

**Insta360 metadata:** EXIF time, gyroscope-based levelling, and per-file mode settings. There is no absolute position. SDK automation can come later, once Insta360 grants you access.

---

## 11. Cloud Architecture and Processing Options

| Option | Cost per scan | Time | Scalability | GPU | Privacy | Maintenance | Verdict |
|---|---|---|---|---|---|---|---|
| **A. Pi records → desktop processes** | About $0 (electricity) | 0.5–2 h, mostly manual editing | One operator | Not needed | Best | Low | **Start here** |
| B. Pi records → cloud processes | About $0.10–1.00 compute + storage (E) | Similar; automatic parts are parallel | High | Not needed for SLAM or extrusion | Good with encryption | Medium (DevOps) | Move here at about 5–10 jobs a day |
| C. Powerful mini PC processes on site | $300–800 extra hardware | Instant preview | None | Optional | Best | High (field PC) | **Avoid** |
| **D. Hybrid: Pi runs QA preview, cloud runs final** | B plus nothing | Best | High | — | Good | Medium | **The target architecture** |

**Scaling path:** put the pipeline steps (§9.3) into containers. The same Docker images run on your desktop (Option A) and later on cloud CPU workers driven by a job queue (Option D). The editor is a web app from day one, so moving it to the cloud changes nothing for operators. GPUs only become necessary if you adopt Gaussian splatting or neural texture generation.

**Storage tiers:**
* Raw data: object storage, moved to an infrequent-access or archive tier after 30–90 days.
* Derived and published files: a hot bucket behind a CDN.

Keep raw data for at least the subscription period, because it lets you re-process customers' tours as algorithms improve.

---

## 12. Web Platform

| Decision | Recommendation | Why |
|---|---|---|
| Engine | **Three.js** (MIT) | Small, flexible and mobile-friendly. Babylon.js is also fine. **Unity WebGL is too heavy** for mobile embeds. [High] |
| 3D format | **glTF 2.0 / GLB**, with Meshopt or Draco geometry compression and KTX2 textures | The web standard; Three.js loads it natively. [High] |
| Point clouds | Internal only (Potree or COPC/LAZ for a QA viewer) | Customers don't need them. |
| Panoramas | Keep the **equirectangular master** (archive) → serve **multi-resolution cube tiles** (512 px tiles; levels up to about 8K) in AVIF or WebP with a JPEG fallback | Fast first paint on mobile; sharp zoom. [High] |
| Pano viewer | Your own Three.js cube renderer, or Photo Sphere Viewer (MIT) / Marzipano (Apache-2.0) for tiled panoramas | — |
| Tour data | `tour.json`: stations {id, xyz, yaw, room_id, level}, links (auto-generated from visibility in the floor plan, editable), rooms {polygon, name}, labels | — |
| Navigation | Dollhouse → click a station marker → animated camera fly-in → pano opens. In pano view: floor "hotspot" arrows to neighbouring stations; a mini-map from the floor plan | — |
| Mobile performance | GLB under about 3 MB; first pano level about 1–2 MB; lazy-load tiles; preload the neighbours of the current station | — |
| Hosting and CDN | **Cloudflare R2** (no egress fees) + CDN, or S3 + CloudFront | Egress is the dominant cost for tours. |
| Accounts and billing | Postgres + an auth provider; **Stripe Billing** for annual subscriptions; embed through an `<iframe>` with a per-tour domain allowlist and optional signed URLs | — |

**Where does processing happen?** Never on the scanning hardware, apart from the QA preview.

---

## 13. Three Shopping Lists

All prices are **USD before local taxes and duties.** (V) = found in a 2026 source; (E) = estimate. Weights are estimates.

### Configuration 1: Minimum Viable (validate and run first paid jobs)

| Item | Price |
|---|---|
| Insta360 X5 standard | $440–550 (V) |
| Unitree L2 (with included adapter and cables) | $419 (V) |
| Raspberry Pi 5 **4GB** | about $110 (E) |
| Pi Active Cooler + basic case | $15 (E) |
| 128–256 GB high-endurance microSD (boot **and** recording in Phase 1) | $25–40 (E) |
| Power: one 20,000 mAh ≥65 W bank with **verified 12 V PDO** + 12 V PD trigger cable + 5.5×2.1→3.5×1.35 adapter (Design B) | $55–90 (E) |
| USB-C PDO tester | $30 (E) |
| Light stand + rod + 3D-printed L2 plate + clamps | $80–120 (E) |
| Cat6 0.5 m, straps, spare camera battery | $35–50 (E) |
| **Total** | **about $1,210–1,425** |

* **Weight:** about 2.5 kg. **Runtime:** about 2.5–3 h per bank. **Scan duration:** one medium apartment in about 45–60 min.
* **Software:** Ubuntu 24.04, ROS 2 Jazzy, unilidar_sdk2, tcpdump, Point-LIO on the desktop, Insta360 Studio, your own Python scripts and a basic Three.js viewer.
* **Limitations:** microSD recording; no 5 A USB budget; a 12 V-dependent bank; manual floor-plan drawing at first.
* **Laptop variant:** skip the Pi and microSD, tether the L2 to a laptop in a backpack, and **save about $150**. This is fine for the first 2–5 test scans.
* **Upgrade path:** add the NVMe HAT and Design A power.

### Configuration 2: Best Value (**recommended**)

| Item | Price |
|---|---|
| Insta360 X5 | $440–550 (V) |
| Unitree L2 | $419 (V) |
| Raspberry Pi 5 4GB + Active Cooler | about $115 (E) |
| Raspberry Pi M.2 HAT+ + 256–512 GB NVMe | $70–130 (E) |
| Case that fits the HAT (vented) | $15–25 (E) |
| 64 GB microSD (boot) + Pi RTC battery | $15–20 (E) |
| Power, Design A: PD 20 V trigger, fuse, Pololu 5 V 5.5 A, Pololu 12 V buck, pigtails, XT30, box | $85–110 (E) |
| One 20,000–25,000 mAh ≥65 W power bank | $50–90 (E) |
| USB-C PDO tester | $30 (E) |
| Light stand / tour tripod, rod, L2 plate, clamps | $90–140 (E) |
| Hard case, cables, spare camera battery | $70–110 (E) |
| **Total** | **about $1,400–1,740** |

* **Staying within $1,500:** take the low end of each range, print the plates yourself and buy the case later.
* **Weight:** about 2.8 kg. **Runtime:** about 3 h (25K bank) per bank. **Scan duration:** up to a 300 m² villa per bank.
* **Software:** as Configuration 1, plus a GLIM pipeline, a web floor-plan editor and the sync service.
* **Known issues:** subnet collision (§6.2 Q4); the L2's FOV orientation decision; Insta360 stitching only on the desktop.
* **Upgrade path:** a second bank, the X6, a production aluminium bracket and the cloud pipeline.

### Configuration 3: Advanced Portable

| Item | Price |
|---|---|
| Insta360 **X6** | $630–700 (V) |
| Unitree L2 **or** a used Livox Mid-360 if found at ≤$700 | $419 (V) / $500–700 (E) |
| Raspberry Pi 5 8GB (on-device preview SLAM) + Active Cooler | about $140–185 (E) |
| M.2 HAT+ + 512 GB NVMe | $80–130 (E) |
| Design A power + **two** ~99 Wh banks (e.g. 2× Anker Prime 26K at $229.99 (V), or cheaper ≥65 W 25K banks) | $170–560 |
| Production aluminium bracket (CNC or laser-cut) + premium stand | $150–250 (E) |
| Hard case, cables, spares, PDO tester | $120–150 (E) |
| **Total** | **about $1,710–2,400** |

* **Weight:** about 3.2 kg plus the spare bank. **Runtime:** 6 h or more with swaps.
* **Verdict:** **don't buy this until Configuration 2 has delivered at least 10 paid tours.** The only real upgrades over Configuration 2 are the camera's low-light quality and runtime.

---

## 14. Exact Field Workflow

| # | Step | Automated? |
|---|---|---|
| 1 | **Before leaving:** batteries charged; previous session synced; `selftest.sh` (L2 packets, disk space, clock) passes on the bench | Self-test is automatic |
| 2 | Arrive; walk the property with the client; **prepare it:** lights on, blinds set, doors open, mirrors noted, toilets closed, pets out | Human |
| 3 | Set up the stand at the entrance; check the rig is level (bubble level on the plate) | Human |
| 4 | Power on the bank. The L2 spins up and the Pi boots (about 30 s). | — |
| 5 | Phone → Pi Wi-Fi → status page: **packets/s ≈ nominal, drops = 0, disk OK, time OK** | Automatic checks; human confirms |
| 6 | Photograph the Pi's clock page with the 360 camera (clock offset) | Human |
| 7 | Press **Start**: pcap and bag begin. Keep the rig **still for 15 s** (IMU initialisation). | Automatic recording |
| 8 | **Station P01:** rig stationary; trigger the camera (app timer or remote, HDR mode); step out of sight; wait for completion and stay still for 10 s or more; optionally press "Station" | Human, with an automatic log |
| 9 | **Carry the whole rig upright** at slow walking pace (under 0.5 m/s, no fast spins) to the next station. Pass through doorways slowly. Sweep each room's perimeter. | Human |
| 10 | Repeat about every 2–4 m and in every room. In corridors, put stations at both ends. **Return to P01 at the end** (closes the loop). | Human |
| 11 | Press **Stop**: manifest, checksums and a drop report are generated. **Check the preview map for gaps before leaving.** | Automatic |
| 12 | Multi-floor: either one continuous session up the stairs (carry the rig, slowly), or one session per floor merged offline | Human |
| 13 | Power off; pack | Human |
| 14 | Office: Pi on the bench supply → auto-sync to desktop/NAS → verified | Automatic |
| 15 | Camera microSD → desktop → Insta360 Studio HDR export (batch) | Semi-automatic |
| 16 | Pipeline: SLAM → clean → floor-plan proposal → station matching | Automatic |
| 17 | **Human edit:** walls, rooms, labels, door positions; check pano yaw and positions | Human (15–45 min) |
| 18 | Generate GLB + tiles + `tour.json` → QA → publish → share link or embed | Automatic + human QA |

**Time estimates for a 100–120 m² apartment with 15–20 stations:** about 15 min setup and preparation, 35–50 min capture, about 10 min teardown. Office time: 30–90 min at first, aiming for under 30 min.

**Move the rig or walk with it?** Walk with the whole rig carried upright and the LiDAR running continuously. **Do not stop and restart the LiDAR between rooms.** One continuous session per floor is better than separate room scans, because it gives a single consistent map without manual merging. [Med]

**Expected field problems:** customers walking through the scan (dynamic points, which you filter out); mirrors and floor-to-ceiling glass (phantom geometry or missing walls, fixed manually); dark rooms where HDR panos take a long time; forgetting to stay still at stations (station matching fails, use the button log); the L2's bright and dark spots; heat inside a closed enclosure in summer; the camera's lens cap or smudges (check the preview every time); battery swaps mid-session (end the session cleanly first).

---

## 15. Risks and Failure Points

| Risk | Likelihood | Impact | Prevention |
|---|---|---|---|
| **Floor plan and Dollhouse automation takes far longer to build than expected** | **High** | High | Build the semi-automatic editor first; accept manual work; automate step by step |
| L2 point quality or drift is not good enough (one public drift report) | Med | High | **Test Unitree's sample bag before buying; test your own apartment in week 1 (return window)** |
| Wrong L2 orientation (floor or ceiling coverage) | Med | Med | Test upright and inverted before building the final bracket |
| Panoramas placed wrongly (yaw or position) | Med | High | Keyed mounts, calibration routine, stationary detection plus the button log, an automatic reprojection check |
| Power brownouts | Med (with naive wiring) | High | Design A; NVMe instead of USB; monitor `get_throttled` |
| Subnet collision on 192.168.1.x | Med | Low–Med | Change the L2 IP or your home subnet |
| GPL or unclear licenses in the processing stack | Med | Med | Prefer GLIM (MIT); keep GPL tools server-side only; get legal review before you sell software |
| Insta360 SDK access or X6 support not granted | Med | Low | Don't depend on it; use the microSD and desktop workflow |
| 2026 price volatility (RAM, NAND, tariffs) | High | Low–Med | Buy minimal specifications; buy when you need the item |
| Import or customs restrictions on LiDAR in your country | Unknown | Med | Check local customs rules before you order |
| Corridor degeneracy, large open halls | Med | Med | Scanning technique; GLIM loop closure; more stations |

**Most likely to cause problems:** the reconstruction software, followed by the L2's data quality. The hardware is the easy part.

---

## 16. Purchase Roadmap

**Phase 0: $0, 1–2 weeks (do this first)**
1. Download Unitree's **L2 indoor sample rosbag** from [`point_lio_unilidar`](https://github.com/unitreerobotics/point_lio_unilidar). Run Point-LIO, then GLIM, on your desktop (Ubuntu 22.04/24.04, ROS 1 or 2).
2. Write the first floor-plan script on that map (gravity alignment → slice → lines → polygons). **If you can't produce a believable floor plan from Unitree's own data, the L2 is the wrong sensor.**
3. If you own a LiDAR iPhone, try a free RoomPlan-based app on your home as a benchmark.

**Phase 1: about $450–500. Buy the Unitree L2 first.**
* Scan your own home with a **laptop tether** and the included power adapter (use an extension cord, or a bank with 12 V for walking).
* Test both orientations; measure the data rate; check the drift (does the start point match when you return?); measure a room with a tape measure and compare.
* **Go/no-go:** wall positions within ±3–5 cm, and no visible double walls after a loop.

**Phase 2: about $500–650. Camera + stand + mount.**
* Insta360 X5, stand, rod and printed plate. Test station matching and yaw calibration on 3–4 rooms. Build the first Three.js viewer.

**Phase 3: about $300–400. Field computer and power.**
* Pi 5 4GB, NVMe HAT and SSD, Design A power, bank, PDO tester. Write the recorder service, status page and sync service.

**Phase 4: after 10 or more paid jobs.**
* Second bank, aluminium bracket, X6 (if needed), cloud pipeline, Stripe.

**Postpone or avoid:** Jetson, 4G/5G router, Ethernet switch, 1–2 TB rig SSD, power station, LiFePO4, Pi 8GB/16GB, Ricoh Theta Z1, Livox Mid-360 at full price, Unity WebGL.

---

## 17. The 20 Critical Questions

1. **Is X6 + L2 + Pi 5 a good architecture?** Yes as an architecture. Change the details: X5 instead of X6, the Pi as recorder only, and regulated power.
2. **Is the L2 the best LiDAR in your budget?** Yes. It is the only official IMU+SLAM-supported option under $700 right now. The Mid-360 is better but about $979; the JT16 is promising but unproven. [Med]
3. **Is the Pi 5 underpowered?** Not for recording. It is the wrong place for final processing.
4. **Is an N100 a better investment?** No for the rig (more power, higher 2026 prices, often AC-only supplies). It can be fine as a home processing box.
5. **Jetson?** No.
6. **Is a computer needed during scanning?** Yes: something must receive the Ethernet UDP stream (Pi or laptop).
7. **Can you record to SSD without on-site processing?** Yes. That is the recommended design. Record pcap + bag.
8. **Is a 20,000 mAh bank enough?** For about 2.5–3 h, yes.
9. **Exact battery?** Any reputable ≥65 W, 20,000–26,800 mAh bank used with Design A. If you want the premium option, the **Anker Prime 26K 300W (99.75 Wh, $229.99)**. Verify PDOs with a tester.
10. **One battery or two?** One for the rig, a second identical one as a spare.
11. **4G/5G router?** No.
12. **Ethernet switch?** No.
13. **Is the camera's battery enough?** Yes, with a spare.
14. **Is 1 TB enough?** Yes, more than enough. 256–512 GB on the rig is fine; put the large storage at home and in the cloud.
15. **Can you stay within $1,500?** Yes: Configuration 1 or the low end of Configuration 2, before local duties.
16. **Biggest technical risk?** Turning SLAM point clouds into a clean, labelled Dollhouse at commercial quality without heavy manual work.
17. **Most likely trouble spot?** Software reconstruction, then L2 data quality, then power wiring.
18. **Is there a simpler architecture?** Yes, for small residential jobs: iPhone Pro + RoomPlan + 360 camera, or simply Matterport with an X5 while you build. Neither is better for a scalable multi-property-type platform.
19. **Hardware you don't need:** Jetson, a 4G router, an Ethernet switch, a power station, a Pi 8GB or 16GB, a 1–2 TB rig SSD, and (initially) the X6.
20. **What to buy first:** nothing. Run Phase 0 on Unitree's free data. Then buy the **L2 alone**.

---

## 18. Final Recommendation

**If I were building this business with $1,000–1,500, this is what I would buy, in this order:**

| Order | Item | Approximate cost |
|---|---|---|
| 0 | Nothing. Run the free L2 sample data through Point-LIO and GLIM and prototype the floor-plan script. | $0 |
| 1 | **Unitree 4D LiDAR L2** | $419 |
| 2 | **Insta360 X5** + spare battery | about $480–590 |
| 3 | Compact light stand, thin rod, printed L2 plate (keyed), clamps | about $100–130 |
| 4 | **Raspberry Pi 5 4GB** + Active Cooler + M.2 HAT+ + 512 GB NVMe + 64 GB boot microSD + RTC battery | about $215–290 |
| 5 | **Design A power:** 20 V PD trigger, 3 A fuse, Pololu D36V50F5 (5 V/5.5 A), Pololu 12 V buck, pigtails, XT30, box, **USB-C PDO tester** | about $115–140 |
| 6 | One ≥65 W, 20,000–25,000 mAh power bank | about $50–90 |
| | **Total** | **about $1,380–1,660** (use the low ends and print your own parts to stay at or under $1,500) |

**Avoid:** Jetson, N100 for the rig, 4G router, Ethernet switch, power station, LiFePO4, Pi 8GB/16GB, a large rig SSD, Ricoh Z1, full-price Mid-360, Unity WebGL, and the X6 until customers ask for better low-light quality.

**Why:** this configuration captures everything a Dollhouse tour needs: metric geometry, a trajectory for placing panoramas, and HDR panoramas. It does that with the cheapest reliable components, a power design that relies only on guaranteed USB-PD behaviour, and a recording format (raw pcap) that keeps every bit, so better algorithms can re-process old jobs later. **Your money and time should go into the reconstruction pipeline and the floor-plan editor. That is what customers pay for.**

### What is buildable today versus what needs development

| Area | Status |
|---|---|
| Recording rig, power, sync, upload | **Buildable now**, about 2–4 weeks of engineering |
| SLAM maps from the L2 | **Buildable now** with existing open source; needs tuning and testing |
| Pano placement through stationary detection | **Needs development**, about 1–2 weeks; low risk |
| Floor plan, rooms, Dollhouse | **Significant development** (2–4 months to a solid semi-automatic tool); highest risk |
| Web viewer, hosting, subscriptions | **Standard web development**, about 1–2 months for an MVP |
| Photoreal textured Dollhouse, Gaussian splats | **R&D**; postpone |

---

### Key sources

* Unitree L2: [product page](https://www.unitree.com/L2), [user manual PDF](https://oss-global-cdn.unitree.com/static/Unitree%204D%20LiDAR%20L2%20User%20Manual.pdf), [manual mirror (Manualslib)](https://www.manualslib.com/manual/3616985/Unitree-4d-Lidar-L2.html), [manual mirror (Reichelt)](https://cdn-reichelt.de/documents/datenblatt/C700/UNITREE4DLIDARL2USERMANUAL.pdf), [shop](https://shop.unitree.com/products/unitree-4d-lidar-l2), [unilidar_sdk2](https://github.com/unitreerobotics/unilidar_sdk2), [point_lio_unilidar](https://github.com/unitreerobotics/point_lio_unilidar)
* Insta360: [X6 product](https://www.insta360.com/product/insta360-x6), [X6 specifications](https://www.insta360.com/specs/x6), [X6 shooting modes](https://onlinemanual.insta360.com/x6/en-us/operating-tutorials/capture-preview/shooting-mode/shooting-modes-intro), [X6 file formats](https://onlinemanual.insta360.com/x6/en-us/operating-tutorials/storage/fileformat), [Desktop SDK guide](https://insta360develop.github.io/Insta360-Developer_Docs/en/x/desktop/guide/), [X6 review (TechRadar)](https://www.techradar.com/cameras/360-cameras/insta360-x6-review), [X6 launch price](https://www.redsharknews.com/insta360-x6-launches-worldwide-8k-360-camera-confirmed-at-669.99), [X5/X6 Black Friday 2026](https://dronexl.co/2026/11/25/insta360-black-friday-2026-deals-x6-first-price-cut/)
* Other cameras: [DJI Osmo 360 specifications](https://www.dji.com/360/specs), [Ricoh Theta A1](https://us.ricoh-imaging.com/products/ricoh360-theta-a1), [Theta Z1 firmware 2026](https://support.ricoh360.com/news/2026-09-08), [Theta USB API on Linux](https://community.theta360.guide/t/ricoh-theta-api-over-usb-cable-x-z1-sc2-v-s-sc-models/65), [Matterport-compatible cameras](https://matterport.com/en-gb/cameras/360-cameras)
* LiDAR alternatives: [Livox Mid-360 specifications](https://www.livoxtech.com/mid-360/specs), [Mid-360 price and Mid-360L](https://dronexl.co/2026/09/21/livox-mid-360l-lidar-half-point-rate-robots/), [Hesai JT16 listing](https://aifitlab.com/products/hesai-jt16-lidar)
* SLAM: [GLIM](https://github.com/koide3/glim), [GLIM sensor guide](https://github.com/koide3/glim/wiki/Sensor-setup-guide), [Mid-360 SLAM benchmark](https://discourse.openrobotics.org/t/slam-benchmark-on-livox-mid-360-public-dataset-our-own-uav-flight-data-kiss-icp-dlio-fast-lio2-glim/57912), [Point-LIO license note (Intel)](https://docs.openedgeplatform.intel.com/dev/_sources/edge-ai-suites/robotics-ai-suite/software_references/humanoid/sample_pipelines/point_lio_demo.md.txt), [L2 drift test video](https://www.youtube.com/watch?v=VnDH1-VbHmw), [CherubelK L2 toolkit](https://github.com/CherubelK/Lidar)
* Raspberry Pi: [USB PD on Pi 5 whitepaper](https://pip-assets.raspberrypi.com/categories/685-app-notes-guides-whitepapers/documents/RP-009856-WP-1-USB%20Power%20delivery%20on%20Raspberry%20Pi%205.pdf), [2026 price rises](https://www.raspberrypi.com/news/more-memory-driven-price-rises/), [Phoronix 2026 pricing](https://phoronix.com/news/raspberry-pi-2026-dram-pricing), [Jeff Geerling Pi 5 power](https://www.jeffgeerling.com/blog/2023/answering-some-questions-about-raspberry-pi-5/)
* Compute: [Jetson Orin Nano Super](https://blogs.nvidia.com/?p=76556), [Beelink EQ14 (internal PSU)](https://www.cnx-software.com/2024/11/25/beelink-eq14-mini-pc-intel-n150-quad-core-twin-lake-processor-built-in-power-supply/)
* Power: [Pololu D36V50F5](https://www.pololu.com/product/4091/specs), [Anker Prime 26K 300W](https://www.anker.com/products/a110a-anker-prime-26k-300w-power-bank)
* Storage market: [SSD prices 2026 (Notebookcheck)](https://www.notebookcheck.net/SSD-prices-explode-by-303-in-a-year-as-AI-fuels-NAND-flash-shortage.1433261.0.html), [Samsung T7 price](https://creativebloq.com/tech/beat-the-memory-crisis-with-24-percent-off-on-one-of-the-best-rated-portable-ssds), [Samsung T9 price](https://gizmodo.com/ai-is-driving-storage-prices-up-samsung-t9-1tb-at-2000mb-s-just-hit-its-best-price-since-the-crisis-started-2000776643)
* Apple RoomPlan: [multi-room scanning](https://developer.apple.com/documentation/roomplan/scanning-the-rooms-of-a-single-structure.md), [WWDC23 session](https://developer.apple.com/videos/play/wwdc2023/10192/)
