#!/usr/bin/env zsh

autoload -Uz add-zsh-hook

## timestamp

DEFAULT_TIMESTAMP="%F{white}%D{%H:%M}:--%f"
TIMESTAMP=$DEFAULT_TIMESTAMP

# show seconds in timestamp when command is about to execute...
function accept-line {
    TIMESTAMP="%F{white}%D{%H:%M:%S}%f"
    zle reset-prompt
    zle .accept-line
}
zle -N accept-line

# ...then reset timestamp back to hiding seconds
function reset-timestamp { TIMESTAMP=$DEFAULT_TIMESTAMP }
add-zsh-hook precmd reset-timestamp

## virtualenv

VIRTUAL_ENV_DISABLE_PROMPT=true
function virtualenv-prompt-info {
    if [[ -n $VIRTUAL_ENV ]]; then
        echo "%F{white}(%F{cyan}${VIRTUAL_ENV:t}%F{white})%f"
    fi
}

## mode

function state-toggle {
    if [[ $TERM == eterm-color ]]; then
        case $KEYMAP in
            opp|vicmd)
                print -n "\033TeRmCmD CursorShape 0"
                print -n "\033TeRmCmD LeaderToggle on"
                ;;
            viins|main)
                print -n "\033TeRmCmD CursorShape 1"
                print -n "\033TeRmCmD LeaderToggle off"
                ;;
        esac
    else
        # DECSCUSR sequences — works in all modern terminals and tmux 3.1+
        case $KEYMAP in
            opp|vicmd) print -n '\e[2 q';;  # block cursor
            viins|main) print -n '\e[6 q';; # line cursor
        esac
    fi
}

VIMODE='❯'
function zle-keymap-select zle-line-init {
    VIMODE=${${KEYMAP/(opp|vicmd)/:}/(main|viins)/❯}
    state-toggle
    zle reset-prompt
    zle -R
}
zle -N zle-keymap-select
zle -N zle-line-init

## vcs

# The same branch/dirty/ahead/behind line as every agent footer (~/.local/bin/git-status-line).
function update-vcs-prompt {
    local vcs
    vcs=$(git-status-line -f zsh 2>/dev/null)
    _prompt_vcs=${vcs:+"%F{white} ${vcs}%f "}
}
add-zsh-hook precmd update-vcs-prompt

## host (computed once per session)
# (_prompt_pwd is updated on chpwd and shell start by directory_tracking.zsh)

if [[ -z $SSH_TTY && -z $SSH_CONNECTION ]]; then
    _prompt_host="%F{cyan}@%m%f"
else
    _prompt_host="%F{red}@%m%f"
fi

## prompt

setopt prompt_subst

BG_JOBS="%F{blue}%(1j. •.)%(2j.%j.)%F{white}%f"

# Keep the first prompt flush; separate subsequent prompts with a blank line.
function update-prompt-spacing {
    _prompt_gap=${_prompt_seen:+$'\n'}
    _prompt_seen=1
}
add-zsh-hook precmd update-prompt-spacing

# Ctrl-L redraws without precmd; omit the gap for this prompt only.
function clear-screen {
    _prompt_gap=''
    zle .clear-screen
}
zle -N clear-screen

# The clear command is followed by precmd, so reset its first-prompt state.
function clear {
    if command clear "$@"; then
        unset _prompt_seen
    else
        return $?
    fi
}

PROMPT='%B${_prompt_gap} %n${_prompt_host}%F{blue}:${_prompt_pwd}%f${_prompt_vcs}$(virtualenv-prompt-info)
 ${TIMESTAMP}${BG_JOBS} %(!.#.$VIMODE) %b'

## TRAMP

if [[ $TERM == "dumb" ]]; then
    export PS1="$ "
fi

## Zellij shell integration

# Zellij reads OSC 133 prompt marks to tell when a command finished and whether it failed:
# its inbox, pane frames and tab bar then report failed commands and long ones that finished
# (docs/zellij.md). Ghostty's own shell integration sends them outside Zellij but does not
# load in Zellij's panes. D carries the previous command's status, so this precmd hook runs
# first, while $? is still that command's.
if [[ -n $ZELLIJ ]]; then
    _osc133_ran=
    function _osc133-precmd {
        local ret=$?
        [[ -n $_osc133_ran ]] && print -n "\e]133;D;$ret\a"
        _osc133_ran=
        print -n "\e]133;A\a"
    }
    function _osc133-preexec {
        _osc133_ran=1
        print -n "\e]133;C\a"
    }
    precmd_functions=(_osc133-precmd ${precmd_functions:#_osc133-precmd})
    add-zsh-hook preexec _osc133-preexec
    PROMPT+=$'%{\e]133;B\a%}'
fi
