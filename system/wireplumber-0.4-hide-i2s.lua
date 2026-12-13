-- Written by Jarvis install.sh (WirePlumber 0.4).
-- Hide the I2S mic/amp card from the desktop audio system, so no desktop app
-- (including the browsers on the dashboard and projector) can see the mic.
table.insert(alsa_monitor.rules, {
  matches = {
    { { "alsa.card_name", "matches", "*googlevoicehat*" } },
    { { "alsa.id", "matches", "*googlevoi*" } },
  },
  apply_properties = { ["device.disabled"] = true },
})
