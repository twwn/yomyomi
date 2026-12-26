# fish completion
complete -c yomyomi-update -f
complete -c yomyomi-update -l check -d "Look for updates and print them"
complete -c yomyomi-update -l notify -d "The same, with a notification"
complete -c yomyomi-update -l fetch -d "Download the models"
complete -c yomyomi-update -l join -d "Make the models for Ollama"
complete -c yomyomi-update -l dictionaries -d "Build the Japanese dictionaries again"
complete -c yomyomi-update -r -F -l adopt -d "Take over the versions in a file"
complete -c yomyomi-update -s h -l help -d "Show a summary"
complete -c yomyomi-update -l version -d "Show the version"
