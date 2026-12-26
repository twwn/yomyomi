-- For ~/.config/hypr/hyprland.lua (Hyprland 0.55 or newer). SUPER is the Windows key.

-- Select an area of the screen
hl.bind("SUPER + U", hl.dsp.exec_cmd("~/.local/bin/yomyomi"))
-- The text marked with the mouse
hl.bind("SUPER + SHIFT + U", hl.dsp.exec_cmd("~/.local/bin/yomyomi -p"))

hl.window_rule({ match = { class = "^yomyomi(-update)?$" }, float = true })
-- Without these the frame of the selection fades into the picture, and the text over videos fades in
hl.layer_rule({ match = { namespace = "^(selection|yomyomi)$" }, no_anim = true })
