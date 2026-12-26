# Nushell completion
module yomyomi-completions {
    def languages [] { [ja he] }
    def directions [] {
        [[value description]; [v vertical] [h horizontal] [auto "find out"]]
    }

    # Read Japanese or Hebrew text on the screen
    export extern yomyomi [
        --primary(-p)                      # Use the text marked with the mouse
        --text(-t): string                 # Use this text
        --image(-i): path                  # Use an image file
        --lang(-l): string@languages       # Language of the text
        --direction(-d): string@directions # Direction of Japanese text, from now on
        --quit                             # End the background process
        --help(-h)                         # Show a summary
        --version                          # Show the version
    ]

    # Write subtitles for Japanese and Hebrew videos
    export extern yomyomi-subs [
        --lang(-l): string@languages       # Language that is spoken
        --no-translation(-n)               # Do not translate
        --force(-f)                        # Write the files of the last time again
        --mkv                              # Write a copy of the video that contains the subtitles
        --srt                              # Write SRT, without voices
        --help(-h)                         # Show a summary
        --version                          # Show the version
        ...videos: glob                    # not path: *.mkv would stay as it is
    ]

    # Update the models and programs that yomyomi uses
    export extern yomyomi-update [
        --check                            # Look for updates and print them
        --notify                           # The same, with a notification
        --fetch                            # Download the models
        --join                             # Make the models for Ollama
        --dictionaries                     # Build the Japanese dictionaries again
        --adopt: path                      # Take over the versions in a file
        --help(-h)                         # Show a summary
        --version                          # Show the version
    ]
}
use yomyomi-completions *
