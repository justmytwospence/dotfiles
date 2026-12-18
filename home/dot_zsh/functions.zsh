#!/usr/bin/env zsh

zmodload zsh/zutil
autoload -U zargs
autoload -U zcalc
autoload -U zed
autoload -U zmv

alias cc='claude --enable-auto-mode'
alias compose='docker compose --compatibility'
alias e=$EDITOR
alias homelab='herdr --remote nuc'  # herdr into the nuc's ~/Projects/homelab agent workspace

# Long-lived pi sessions outgrow Node's default ~4 GB heap and abort with a V8 OOM
# after a few days; raise the ceiling to 16 GB. herdr's `agent start` launches pi
# through this interactive shell, so it gets this too. Child processes inherit it.
# Every interactive Pi is held by PiFi where its CLI is installed (docs/agents.md): the
# terminal is a view, so closing it leaves the session running. PIFI_RUN=0 pi opts one out.
pi() {
    local -x NODE_OPTIONS="--max-old-space-size=16384${NODE_OPTIONS:+ $NODE_OPTIONS}"
    if (( $+commands[pifi] )); then command pifi run -- "$@"; else command pi "$@"; fi
}

# Explicitly upgrade one cask without permanently changing its pin state.
brew-upgrade-explicit() {
    if (( $# != 1 )) || [[ -z $1 || $1 == -* ]]; then
        print -u2 'Usage: brew-upgrade-explicit <cask>'
        return 2
    fi

    local cask=$1 pins result=0 repin_result=0
    local -a pinned_casks
    pins=$(command brew list --cask --pinned) || return $?
    pinned_casks=("${(@f)pins}")
    if (( ${pinned_casks[(Ie)$cask]} )); then
        {
            command brew unpin --cask "$cask" &&
                command brew upgrade --cask "$cask"
            result=$?
        } always {
            command brew pin --cask "$cask"
            repin_result=$?
            (( repin_result == 0 )) || result=$repin_result
        }
        return $result
    fi
    command brew upgrade --cask "$cask"
}

# Launch yazi and cd to the chosen directory on quit (q to cd, Q to stay).
y() {
    local tmp cwd
    tmp=$(mktemp -t "yazi-cwd.XXXXXX") || return 1
    command yazi "$@" --cwd-file="$tmp"
    if cwd=$(command cat -- "$tmp" 2>/dev/null) && [[ -n $cwd && $cwd != $PWD && -d $cwd ]]; then
        builtin cd -- "$cwd"
    fi
    command rm -f -- "$tmp"
}

alias sl=ls
alias zcp='zmv -C'
alias zln='zmv -L'

if [[ $(uname) == Darwin ]]; then
    alias dircolors=gdircolors
    alias l='gls -ahl --color=auto --group-directories-first'
    alias ls='gls --color=auto --group-directories-first'
else
    alias l='ls -ahl --color=auto --group-directories-first'
    alias ls='ls --color=auto --group-directories-first'
fi
