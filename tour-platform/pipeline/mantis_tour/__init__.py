"""Mantis Tours processing pipeline.

Turns one scan (scanner path + point cloud + 360 photos) into a tour folder
that the web viewer can open.

Conventions used everywhere in this package:
  * metres, right-handed, Z up (the usual LiDAR convention)
  * yaw / heading in degrees, counter-clockwise from +X when seen from above
  * time in seconds on the scanner's clock unless stated otherwise
"""

__version__ = "0.1.0"
