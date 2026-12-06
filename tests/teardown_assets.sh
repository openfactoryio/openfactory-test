#!/usr/bin/env bash

# Remove Assets
ofa device down /workspaces/openfactory-test/ressources/devices
ofa apps down /workspaces/openfactory-test/ressources/apps/openfactory-monitor
ofa apps down /workspaces/openfactory-test/ressources/apps/demo
ofa apps down /workspaces/openfactory-test/ressources/apps/fastapiDemo
ofa apps down /workspaces/openfactory-test/ressources/apps/flaskDemo
ofa apps down /workspaces/openfactory-test/ressources/apps/streamlitDemo
