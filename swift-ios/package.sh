#!/var/jb/usr/bin/bash
# Package swift-ios into a rootless .deb that can be reinstalled.
set -euo pipefail

SRC="${1:-/var/jb/var/mobile/tools/swift-ios}"
VERSION="${VERSION:-1.0.0}"
ARCH="iphoneos-arm64"
OUT="${OUT:-/var/jb/var/mobile/tools/dist}"
PKG="com.davghz.swift-ios"
ROOT="$OUT/root"

rm -rf "$ROOT"
mkdir -p "$ROOT/DEBIAN"
mkdir -p "$ROOT/var/jb/usr/local/bin"
mkdir -p "$ROOT/var/jb/usr/share/swift-ios"

install -m 755 "$SRC/swift-ios" "$ROOT/var/jb/usr/local/bin/swift-ios"
cp -R "$SRC/libexec" "$ROOT/var/jb/usr/share/swift-ios/"
cp -R "$SRC/share" "$ROOT/var/jb/usr/share/swift-ios/"
find "$ROOT/var/jb/usr/share/swift-ios" -type f -exec chmod 755 {} \;

cat > "$ROOT/DEBIAN/control" <<EOF
Package: $PKG
Name: swift-ios
Version: $VERSION
Architecture: $ARCH
Maintainer: davghz
Depends: swift-5.7.2, ldid
Section: Development
Priority: optional
Description: Build and sign Swift for jailbroken iOS 15+ on device.
 Wraps the Procursus Swift 5.7.2 compiler with the iOS standard library from
 the theos SDK, supplies the clang C headers it does not find on its own, and
 signs every product with platform-application entitlements — without which
 dyld SIGKILLs the binary before main(). Subcommands: discover, doctor, build,
 module, sign, env.
EOF

cat > "$ROOT/DEBIAN/postinst" <<'EOF'
#!/var/jb/bin/sh
set -e
chmod 755 /var/jb/usr/local/bin/swift-ios 2>/dev/null || true
echo "swift-ios installed. Verify with: swift-ios doctor"
EOF
chmod 755 "$ROOT/DEBIAN/postinst"

dpkg-deb --build --root-owner-group "$ROOT" "$OUT/${PKG}_${VERSION}_${ARCH}.deb" 2>&1 | tail -3
ls -la "$OUT"/*.deb
