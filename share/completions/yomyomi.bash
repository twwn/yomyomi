# bash completion for yomyomi, yomyomi-subs and yomyomi-update; needs bash-completion 2.12 or newer
# shellcheck shell=bash disable=SC2034

_comp_cmd_yomyomi() {
    local cur prev words cword was_split comp_args options
    _comp_initialize -s -- "$@" || return
    case ${1##*/} in
        yomyomi-subs) options='-l --lang -n --no-translation -f --force --mkv --srt -h --help --version' ;;
        yomyomi-update) options='--check --notify --fetch --join --dictionaries --adopt -h --help --version' ;;
        *) options='-p --primary -t --text -i --image -l --lang -d --direction --quit -h --help --version' ;;
    esac
    case $prev in
        -l | --lang) _comp_compgen -- -W 'ja he'; return ;;
        -d | --direction) _comp_compgen -- -W 'v h auto'; return ;;
        -t | --text) return ;;
        -i | --image | --adopt) _comp_compgen_filedir; return ;;
    esac
    [[ ! $was_split ]] || return
    if [[ $cur == -* ]]; then
        _comp_compgen -- -W "$options"
    elif [[ ${1##*/} == yomyomi-subs ]]; then
        _comp_compgen_filedir
    fi
} && complete -F _comp_cmd_yomyomi yomyomi yomyomi-subs yomyomi-update
