# fish completion
complete -c yomyomi -f
complete -c yomyomi -s p -l primary -d "Use the text marked with the mouse"
complete -c yomyomi -x -s t -l text -d "Use this text"
complete -c yomyomi -r -F -s i -l image -d "Use an image file"
complete -c yomyomi -x -s l -l lang -a "ja he" -d "Language of the text"
complete -c yomyomi -x -s d -l direction -a "v\t'vertical' h\t'horizontal' auto\t'find out'" -d "Direction of Japanese text, from now on"
complete -c yomyomi -l quit -d "End the background process"
complete -c yomyomi -s h -l help -d "Show a summary"
complete -c yomyomi -l version -d "Show the version"
