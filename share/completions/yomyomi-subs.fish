# fish completion
complete -c yomyomi-subs -x -s l -l lang -a "ja he" -d "Language that is spoken"
complete -c yomyomi-subs -s n -l no-translation -d "Do not translate"
complete -c yomyomi-subs -s f -l force -d "Write the files of the last time again"
complete -c yomyomi-subs -l mkv -d "Write a copy of the video that contains the subtitles"
complete -c yomyomi-subs -l srt -d "Write SRT, without voices"
complete -c yomyomi-subs -s h -l help -d "Show a summary"
complete -c yomyomi-subs -l version -d "Show the version"
