#!/usr/bin/env bash
input=$(cat)

# printf/awk float formatting must not depend on the user's locale
export LC_NUMERIC=C

# -- Parse all fields in one jq call (`?` guards missing keys) --
eval "$(printf '%s' "$input" | jq -r '
    def qentries:
        ((.quota // {}) | to_entries
         | map(select((.value | type) == "object"
                      and (.value.disabled // false | not)
                      and (.value.remaining_fraction | type) == "number"))
         | sort_by(.value.reset_in_seconds // 999999999));
    def qused(e):
        if e == null then -1
        else (((1 - e.value.remaining_fraction) * 100 + 0.5) | floor | if . < 0 then 0 elif . > 100 then 100 else . end)
        end;
    (qentries) as $q |
    @sh "model=\(.model.display_name // "")",
    @sh "effort=\(.model.effort // "")",
    @sh "used_pct=\(.context_window.used_percentage // 0 | floor)",
    @sh "cwd=\(.workspace.current_dir // .cwd // "")",
    @sh "cycle_mode=\(.cycle_mode // "")",
    @sh "vim_mode=\(.vim.mode // "")",
    @sh "term_width=\(.terminal_width // 0 | floor)",
    @sh "cost_usd=\(.cost.total_usd // 0)",
    @sh "running_subagents=\([(.subagents // [])[] | select(.status == "running")] | length)",
    @sh "task_count=\(.task_count // 0 | floor)",
    @sh "artifact_count=\(.artifact_count // 0 | floor)",
    @sh "q1_used=\(qused($q[0]))",
    @sh "q1_reset=\($q[0].value.reset_in_seconds // 0 | floor)",
    @sh "q1_key=\($q[0].key // "")",
    @sh "q2_used=\(qused($q[1]))",
    @sh "q2_reset=\($q[1].value.reset_in_seconds // 0 | floor)",
    @sh "q2_key=\($q[1].key // "")"
' 2>/dev/null)"

cwd=${cwd:-$PWD}

# -- Terminal width --
cols=$term_width
case "$cols" in ''|0) cols=${COLUMNS:-200} ;; esac
[ -n "$AGY_STATUSLINE_COLS" ] && cols=$AGY_STATUSLINE_COLS

# Hold two columns free so 2-wide Nerd Font icons never wrap the status row.
STATUS_WIDTH_MARGIN=2
cols=$(( cols - STATUS_WIDTH_MARGIN ))
[ "$cols" -lt 1 ] && cols=1

# -- Colors (ANSI palette so Ghostty auto light/dark applies automatically) --
cyan='\033[36m'  blue='\033[34m'  green='\033[32m'
yellow='\033[33m' red='\033[31m'  magenta='\033[35m'
default_fg='\033[39m'
reset='\033[0m'

# -- Nerd Font icons (matching Claude Code statusline; each budgeted as 2 cells) --
icon_model=$'\U000F06A9'     # nf-md-robot
icon_dir=$'\U000F024B'       # nf-md-folder
icon_branch=$'\UE725'        # nf-dev-git_branch
icon_ctx=$'\U000F05AF'       # nf-md-window_maximize
icon_block=$'\U000F0954'     # nf-md-timer_sand
icon_week=$'\U000F00ED'      # nf-md-calendar
ICON_W=2

sep_str=" "
SEP_W=${#sep_str}

threshold_color() {
    local pct=$1
    if   [ "$pct" -ge 80 ]; then printf '%s' "$red"
    elif [ "$pct" -ge 50 ]; then printf '%s' "$yellow"
    else                         printf '%s' "$blue"
    fi
}

build_gauge() {
    local _var=$1 color=$2 icon=$3 value=$4 pct=$5 width=$6
    if [ "$width" -gt 0 ]; then
        local filled=$(( pct * width / 100 ))
        [ "$filled" -gt "$width" ] && filled=$width
        local empty=$(( width - filled ))
        local bar="" i
        for ((i = 0; i < filled; i++)); do bar+="█"; done
        for ((i = 0; i < empty; i++)); do bar+="░"; done
        printf -v "$_var" '%s%s%s %s %s%s' "$sep_str" "$color" "$icon" "$bar" "$value" "$reset"
    else
        printf -v "$_var" '%s%s%s %s%s' "$sep_str" "$color" "$icon" "$value" "$reset"
    fi
}

truncate_left() {
    local max=$1 s=$2
    if [ "${#s}" -gt "$max" ]; then
        printf '…%s' "${s: -$((max - 1))}"
    else
        printf '%s' "$s"
    fi
}

fmt_reset() {
    local secs=$1
    if [ "$secs" -ge 86400 ]; then
        printf '%dd' $(( secs / 86400 ))
    elif [ "$secs" -ge 3600 ]; then
        printf '%dh%dm' $(( secs / 3600 )) $(( secs % 3600 / 60 ))
    elif [ "$secs" -gt 0 ]; then
        printf '%dm' $(( secs / 60 ))
    fi
}

# -- Directory & git (docs/git-status.md contract) --
git_root=$(git -C "$cwd" rev-parse --show-toplevel 2>/dev/null)
in_worktree=0
if [ -n "$git_root" ]; then
    git_dir=$(git -C "$cwd" rev-parse --absolute-git-dir 2>/dev/null)
    git_common_dir=$(git -C "$cwd" rev-parse --git-common-dir 2>/dev/null)
    case "$git_common_dir" in
        /*) ;;
        '') ;;
        *) git_common_dir=$(cd "$cwd" && cd "$git_common_dir" 2>/dev/null && pwd -P) ;;
    esac
    if [ -n "$git_common_dir" ] && [ "$git_dir" != "$git_common_dir" ]; then
        in_worktree=1
        short_dir=$(basename "$(dirname "$git_common_dir")")
    else
        short_dir=$(basename "$git_root")
        sub="${cwd#"$git_root"}"
        [ -n "$sub" ] && short_dir="${short_dir}${sub}"
    fi
else
    short_dir="${cwd/#$HOME/\~}"
fi
short_dir=$(truncate_left 22 "$short_dir")

branch=$(git -C "$cwd" symbolic-ref --short HEAD 2>/dev/null)
[ -z "$branch" ] && [ -n "$git_root" ] && branch="detached:$(git -C "$cwd" rev-parse --short=7 HEAD 2>/dev/null)"
if [ "$in_worktree" = "0" ]; then
    branch=$(truncate_left 22 "$branch")
fi

git_marks=""
git_marks_w=0
if [ -n "$branch" ] && command -v git-status-line >/dev/null 2>&1; then
    git_marks=$(git-status-line -m -f ansi "$cwd" 2>/dev/null)
    plain=${git_marks//$'\e'\[[0-9][0-9]m/}
    plain=${plain//$'\e'\[[0-9]m/}
    for sym in ↑ ↓; do plain=${plain//$sym/x}; done
    git_marks_w=${#plain}
fi

# -- Vim mode badge (matches built-in: omitted in NORMAL) --
seg_vim=""
seg_vim_w=0
case "$vim_mode" in
    INSERT)
        vim_txt="-- INSERT --"
        seg_vim="${green}${vim_txt}${reset}${sep_str}"
        seg_vim_w=$(( ${#vim_txt} + SEP_W ))
        ;;
    VISUAL)
        vim_txt="-- VISUAL --"
        seg_vim="${magenta}${vim_txt}${reset}${sep_str}"
        seg_vim_w=$(( ${#vim_txt} + SEP_W ))
        ;;
    "VISUAL LINE")
        vim_txt="-- V-LINE --"
        seg_vim="${magenta}${vim_txt}${reset}${sep_str}"
        seg_vim_w=$(( ${#vim_txt} + SEP_W ))
        ;;
esac

# -- Static segments --
model_txt="${model:-...}"
if [ -n "$effort" ]; then
    case "$model_txt" in
        *"("*")") ;;
        *) model_txt="${model_txt} (${effort})" ;;
    esac
fi
seg_model="${magenta}${icon_model} ${model_txt}${reset}"
seg_model_w=$(( ICON_W + 1 + ${#model_txt} ))

seg_mode=""
seg_mode_w=0
case "$cycle_mode" in
    plan)
        seg_mode="${sep_str}${yellow}[plan]${reset}"
        seg_mode_w=$(( SEP_W + 6 ))
        ;;
    accept-edits)
        seg_mode="${sep_str}${cyan}[edits]${reset}"
        seg_mode_w=$(( SEP_W + 7 ))
        ;;
esac

seg_dir="${sep_str}${blue}${icon_dir} ${short_dir}${reset}"
seg_dir_w=$(( SEP_W + ICON_W + 1 + ${#short_dir} ))

seg_branch=""
seg_branch_w=0
if [ -n "$branch" ]; then
    seg_branch="${sep_str}${cyan}${icon_branch} ${branch}${reset}"
    seg_branch_w=$(( SEP_W + ICON_W + 1 + ${#branch} ))
    if [ -n "$git_marks" ]; then
        seg_branch+=" ${git_marks}"
        seg_branch_w=$(( seg_branch_w + 1 + git_marks_w ))
    fi
fi

# Active subagents / background tasks / artifacts
active_parts=""
[ "${running_subagents:-0}" -gt 0 ] && active_parts="${active_parts:+$active_parts }sub:${running_subagents}"
[ "${task_count:-0}" -gt 0 ] && active_parts="${active_parts:+$active_parts }bg:${task_count}"
[ "${artifact_count:-0}" -gt 0 ] && active_parts="${active_parts:+$active_parts }art:${artifact_count}"
seg_active=""
seg_active_w=0
if [ -n "$active_parts" ]; then
    seg_active="${sep_str}${yellow}${active_parts}${reset}"
    seg_active_w=$(( SEP_W + ${#active_parts} ))
fi

# Estimated session cost
seg_cost=""
seg_cost_w=0
case "$cost_usd" in
    ''|0|0.0) ;;
    *)
        cost_txt=$(printf '$%.2f' "$cost_usd" 2>/dev/null)
        if [ -n "$cost_txt" ] && [ "$cost_txt" != '$0.00' ]; then
            seg_cost="${sep_str}${default_fg}${cost_txt}${reset}"
            seg_cost_w=$(( SEP_W + ${#cost_txt} ))
        fi
        ;;
esac

# -- Quota gauges (up to two buckets, shortest window first) --
have_q1=0; seg_q1_w=0; q1_val=""; q1_color=$blue; q1_icon=$icon_block
if [ "${q1_used:--1}" -ge 0 ]; then
    have_q1=1
    q1_val="${q1_used}%"
    q1_r=$(fmt_reset "${q1_reset:-0}")
    [ -n "$q1_r" ] && q1_val="${q1_val} ${q1_r}"
    [ "${q1_reset:-0}" -ge 86400 ] && q1_icon=$icon_week
    case "$q1_key" in *week*) q1_icon=$icon_week ;; esac
    q1_color=$(threshold_color "$q1_used")
    seg_q1_w=$(( SEP_W + ICON_W + 1 + ${#q1_val} ))
fi

have_q2=0; seg_q2_w=0; q2_val=""; q2_color=$blue; q2_icon=$icon_week
if [ "${q2_used:--1}" -ge 0 ]; then
    have_q2=1
    q2_val="${q2_used}%"
    q2_r=$(fmt_reset "${q2_reset:-0}")
    [ -n "$q2_r" ] && q2_val="${q2_val} ${q2_r}"
    [ "${q2_reset:-0}" -lt 86400 ] && [ "${q2_reset:-0}" -gt 0 ] && q2_icon=$icon_block
    q2_color=$(threshold_color "$q2_used")
    seg_q2_w=$(( SEP_W + ICON_W + 1 + ${#q2_val} ))
fi

pct_txt="${used_pct:-0}%"
ctx_no_bar_w=$(( SEP_W + ICON_W + 1 + ${#pct_txt} ))
ctx_color=$(threshold_color "${used_pct:-0}")

# -- Responsive layout --
MIN_BAR=8
MAX_BAR=30

total_fixed_w() {
    echo $(( seg_vim_w + seg_model_w + seg_mode_w + seg_dir_w + seg_branch_w
           + seg_active_w + seg_cost_w + seg_q1_w + seg_q2_w + ctx_no_bar_w ))
}

remaining=$(( cols - $(total_fixed_w) ))
num_bars=$(( 1 + have_q1 + have_q2 ))
bar_width=0
if [ "$remaining" -ge $(( num_bars * MIN_BAR + num_bars )) ]; then
    bar_width=$(( (remaining - num_bars) / num_bars ))
    [ "$bar_width" -gt "$MAX_BAR" ] && bar_width=$MAX_BAR
fi

if [ "$bar_width" = "0" ]; then
    for drop_var in seg_active seg_cost seg_mode seg_q2 seg_q1 seg_branch seg_dir; do
        [ "$cols" -ge "$(total_fixed_w)" ] && break
        case "$drop_var" in
            seg_q1) seg_q1_w=0; have_q1=0 ;;
            seg_q2) seg_q2_w=0; have_q2=0 ;;
            *) eval "$drop_var=''"; eval "${drop_var}_w=0" ;;
        esac
    done
fi

seg_q1=""
[ "$have_q1" = "1" ] && build_gauge seg_q1 "$q1_color" "$q1_icon" "$q1_val" "$q1_used" "$bar_width"
seg_q2=""
[ "$have_q2" = "1" ] && build_gauge seg_q2 "$q2_color" "$q2_icon" "$q2_val" "$q2_used" "$bar_width"
build_gauge seg_ctx "$ctx_color" "$icon_ctx" "$pct_txt" "${used_pct:-0}" "$bar_width"

printf '%b' "${seg_vim}${seg_model}${seg_mode}${seg_dir}${seg_branch}${seg_active}${seg_cost}${seg_q1}${seg_q2}${seg_ctx}"
