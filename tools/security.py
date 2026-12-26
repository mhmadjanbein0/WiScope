"""How well a network is protected, judged by what it announces about itself."""

SECURITY = {  # security: (is it good?, what it means)
    "Open": (False, "has no password. Wi-Fi does not encrypt anything here, so everybody nearby "
                    "can read what websites and apps do not encrypt themselves"),
    "WEP": (False, "uses WEP, which can be broken within minutes. Change it to WPA2 or WPA3"),
    "WPA": (False, "uses the first WPA, which is outdated. Change it to WPA2 or WPA3"),
    "WPA2": (True, "uses WPA2. That is safe as long as the password is long and unusual"),
    "WPA2/WPA3": (True, "offers WPA3, and WPA2 for older devices"),
    "WPA3": (True, "uses WPA3, the newest protection"),
    "Enterprise": (True, "gives every user a login of their own (WPA Enterprise)"),
    "OWE": (True, "needs no password, but encrypts anyway (OWE)"),
}
UNKNOWN = (None, "has a security type that WiScope does not know")

WPS_ON = ("WPS is on", False,
          "It lets a device join without the password, with a button or a PIN of 8 digits. On some "
          "routers the PIN can be guessed within hours. Turn WPS off in the router if you do not "
          "need it.")
WPS_OFF = ("WPS is off", True, "Nobody can join with a button or a PIN instead of the password.")
OLD_WPA = ("The first WPA is still allowed", False,
           "It is outdated. Choose WPA2 alone, or WPA2 with WPA3, in the router. Very old devices "
           "may then be unable to join.")
PMF = {
    "off": ("Disconnect messages are not protected", False,
            "Anybody nearby can fake them and throw devices off the network. The setting against "
            "it is called PMF, 802.11w or Protected Management Frames. WPA3 always has it."),
    "optional": ("Disconnect messages are protected for devices that support it", True,
                 "Faked ones do not work on those devices (PMF is optional). Old devices are "
                 "still open to them."),
    "required": ("Disconnect messages are protected", True,
                 "Faked ones do not throw devices off the network (PMF is required)."),
}


def is_weak(security):
    return SECURITY.get(security, UNKNOWN)[0] is False


def check(network):
    """What to know about a network, as [{"title", "good": True, False or None, "text"}]. The
    first one is about its encryption. What it did not announce is left out."""
    good, meaning = SECURITY.get(network["security"], UNKNOWN)
    found = [(f"Encryption: {network['security']}", good, f"The network {meaning}.")]
    if network["old_wpa"]:
        found.append(OLD_WPA)
    if network["wps"] is not None:
        found.append(WPS_ON if network["wps"] else WPS_OFF)
    if network["pmf"] is not None:
        found.append(PMF[network["pmf"]])
    return [{"title": title, "good": good, "text": text} for title, good, text in found]
