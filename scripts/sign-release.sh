#!/bin/bash
set -e

echo "========================================"
echo " AnisGuard macOS/Linux Binary Signer"
echo "========================================"

TARGET_FILE="../gem-core"
CERT_ID="${SIGNING_CERT_ID}" # e.g. "Developer ID Application: John Doe (TEAMID)"

if [ ! -f "$TARGET_FILE" ]; then
    echo "[ERROR] Target binary not found: $TARGET_FILE"
    exit 1
fi

if [ "$(uname)" != "Darwin" ]; then
    echo "[INFO] Not running on macOS. Skipping Apple codesign."
    exit 0
fi

if [ -z "$CERT_ID" ]; then
    echo "[ERROR] Developer ID certificate not provided."
    echo "Please set the SIGNING_CERT_ID environment variable."
    exit 1
fi

echo "Signing $TARGET_FILE with certificate ID: $CERT_ID..."

# Codesign requires the hardened runtime (--options runtime) for notarization
codesign --force --options runtime --sign "$CERT_ID" --timestamp "$TARGET_FILE"

# Verify the signature
echo "Verifying signature..."
codesign --verify --verbose "$TARGET_FILE"
spctl -a -t exec -vv "$TARGET_FILE"

echo "Success! Binary $TARGET_FILE has been signed and is ready for notarization (xcrun altool)."
