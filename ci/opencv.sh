#!/usr/bin/env bash
# rembg and opencv-python fight over the same cv2 folder; uninstalling them leaves it half-empty, so a plain reinstall
# gives a cv2 with no CascadeClassifier (face detection silently off). Wipe the folder, then install the headless build once.
pip uninstall -y opencv-python opencv-contrib-python opencv-python-headless opencv-contrib-python-headless >/dev/null 2>&1 || true
SP=$(python -c "import sysconfig; print(sysconfig.get_paths()['purelib'])")
rm -rf "$SP/cv2"
pip install --no-cache-dir --no-deps "opencv-python-headless>=4.9,<5"
python -c "import cv2; cv2.CascadeClassifier; print('OpenCV ok', cv2.__version__)" || echo "OpenCV still broken: thumbnails pick on sharpness, clips crop the centre"
