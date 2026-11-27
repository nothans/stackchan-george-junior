#!/bin/bash
# Copy the brain to the Raspberry Pi, install it as the stackchan-brain service, and (re)start it.
#
#   bash deploy.sh                          # to pi@raspberrypi.local, or [deploy] ssh in brain.local.toml
#   PI=me@my-pi.local bash deploy.sh        # to another Pi
#
# Needs SSH key access to the Pi and uv there (curl -LsSf https://astral.sh/uv/install.sh | sh).
# Downloads the Piper voice (about 80 MB) and the Vosk model (about 40 MB) the first time.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
LOCAL="$HERE/brain.local.toml"

from_local=""
if [ -f "$LOCAL" ]; then
  from_local=$(sed -n 's/^ssh *= *"\(.*\)".*/\1/p' "$LOCAL" | head -1)
fi
PI=${PI:-${from_local:-pi@raspberrypi.local}}
echo "deploying to $PI"

files=("$HERE/stackchan_brain.py" "$HERE/voice.toml" "$HERE/brain.toml")
[ -f "$LOCAL" ] && files+=("$LOCAL")
ssh "$PI" 'mkdir -p ~/stackchan/voices ~/stackchan/cache'
scp -q "${files[@]}" "$PI:stackchan/"

# The Piper voice model, once
ssh "$PI" 'cd ~/stackchan/voices && m=en_US-libritts_r-medium && [ -f $m.onnx ] || {
  echo "downloading the Piper voice..."
  base=https://huggingface.co/rhasspy/piper-voices/resolve/v1.0.0/en/en_US/libritts_r/medium
  curl -sSfL -o $m.onnx.tmp $base/$m.onnx && mv $m.onnx.tmp $m.onnx && curl -sSfL -o $m.onnx.json $base/$m.onnx.json; }'

# The Vosk model, once, if the settings point at the default folder
ssh "$PI" 'cd ~/stackchan && m=vosk-model-small-en-us-0.15 &&
  if ! grep -qs "^vosk_model" brain.local.toml && [ ! -d $m ]; then
    echo "downloading the Vosk model..."
    curl -sSfL -o $m.zip https://alphacephei.com/vosk/models/$m.zip && unzip -q $m.zip && rm $m.zip
  fi'

# JARVIS needs espeak-ng only when a TV is set up
if [ -f "$LOCAL" ] && grep -qs '^url *= *"http' "$LOCAL"; then
  ssh "$PI" 'command -v espeak-ng >/dev/null || echo "warning: [cable82] is set, so install espeak-ng: sudo apt install espeak-ng"'
fi

# The service runs as the SSH user, from their home folder
ssh "$PI" 'set -e
  uv=$(command -v uv || echo "$HOME/.local/bin/uv")
  [ -x "$uv" ] || { echo "uv is missing on the Pi: curl -LsSf https://astral.sh/uv/install.sh | sh"; exit 1; }
  sed -e "s#@USER@#$(id -un)#g" -e "s#@HOME@#$HOME#g" -e "s#@UV@#$uv#g" > /tmp/stackchan-brain.service' \
  < "$HERE/stackchan-brain.service"
ssh "$PI" 'sudo mv /tmp/stackchan-brain.service /etc/systemd/system/ &&
  sudo systemctl daemon-reload && sudo systemctl enable -q stackchan-brain && sudo systemctl restart stackchan-brain &&
  sleep 2 && systemctl --no-pager --lines=5 status stackchan-brain | tail -6'
