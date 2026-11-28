# Glossary

ankerctl
:   Local control software for AnkerMake M5 printers: a web UI, slicer upload endpoint and CLI,
    built on `libflagship`. This project uses the [doublegate fork](https://github.com/doublegate/ankermake-m5-protocol)
    of Django1982's version of the original Ankermgmt project.

AnkerMake cloud
:   Anker's servers for login, printer configuration, the MQTT broker printers connect to, and
    firmware updates.

Connector (OctoPrint 2.0)
:   A plugin type that lets OctoPrint talk to a printer over something other than USB serial,
    through the `ConnectedPrinter` class. The basis of the [OctoPrint bridge](../design/octoprint-bridge.md).

DUID
:   The PPPP device identifier the printer uses; issued by the cloud at setup, needed to talk to the
    printer over PPPP.

libflagship
:   The protocol library inside ankerctl, generated from the protocol specification by `transwarp`.

MQTT
:   The publish/subscribe protocol the M5 uses for state and commands, over TLS, through a broker
    (Anker's today; a local Mosquitto after phase 8).

PPPP
:   The peer-to-peer UDP protocol the M5 uses on the LAN for video and file transfer.

OctoPrint-compatible API
:   The subset of OctoPrint's REST API ankerctl answers, so slicers and OctoPrint clients can use it.

Tailnet
:   Your private Tailscale network; the Pi and your devices are members, and nothing else can reach
    the Pi.

Temporary private fork
:   A private copy of a GitHub repository created from a draft security advisory, used to develop
    security fixes without revealing them.
