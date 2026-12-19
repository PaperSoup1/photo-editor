#!/bin/zsh
# Double-click to open the photo editor with the Mac helper. It asks which folder of photos to open.
here="${0:A:h}"
for py in python3 /opt/homebrew/bin/python3 /usr/local/bin/python3 /Library/Frameworks/Python.framework/Versions/*/bin/python3(N) /usr/bin/python3; do
  if "$py" -c "import PIL, numpy" 2>/dev/null; then
    "$py" "$here/server.py" "$@" || read -k1 "?Press any key to close."
    exit
  fi
done
echo "This needs Python with two add-ons. Run this, then open the editor again:"
echo "  python3 -m pip install pillow numpy"
read -k1 "?Press any key to close."
