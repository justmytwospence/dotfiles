{{- if hasPrefix "mac-" .host -}}
# Zellij.app (docs/zellij.md): the Zellij terminal's desktop app, with the menu bar inbox and
# the desktop notifications. It runs its own signed copy of zellij, which `zellij setup
# --install-desktop-entry` writes from the Homebrew one, so a `brew upgrade` leaves the app
# on the old release until it is installed again. This keeps ~/Applications/Zellij.app at
# Homebrew's version, and installs it on a Mac that has never had it. A running app keeps
# its release until it is quit (Quit Zellij in its menu); its sessions keep running.
converge_zellij_app() {
    local zellij plist="$HOME/Applications/Zellij.app/Contents/Info.plist" want have
    zellij=$(command -v zellij) || return 0
    want=$("$zellij" --version | awk '{print $2}')
    have=$(plutil -extract CFBundleShortVersionString raw -o - "$plist" 2>/dev/null)
    [ "$have" = "$want" ] && return 0
    step "zellij-app: install Zellij.app $want${have:+ (was $have)}"
    "$zellij" setup --install-desktop-entry </dev/null >/dev/null || return 1
    have=$(plutil -extract CFBundleShortVersionString raw -o - "$plist" 2>/dev/null)
    if [ "$have" != "$want" ]; then
        echo "zellij-app: Zellij.app is ${have:-missing}, not $want" >&2
        return 1
    fi
    if pgrep -qf "Zellij.app/Contents/MacOS/zellij"; then
        echo "    the running app is still the old release: quit it from its menu bar icon"
    fi
}
run converge_zellij_app
{{- end }}
