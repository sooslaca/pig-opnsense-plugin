<?php

/*
 * Copyright (C) 2026 Laszlo Soos
 * All rights reserved.
 *
 * Redistribution and use in source and binary forms, with or without
 * modification, are permitted provided that the following conditions are met:
 *
 * 1.  Redistributions of source code must retain the above copyright notice,
 *     this list of conditions and the following disclaimer.
 *
 * 2.  Redistributions in binary form must reproduce the above copyright notice,
 *     this list of conditions and the following disclaimer in the documentation
 *     and/or other materials provided with the distribution.
 *
 * THIS SOFTWARE IS PROVIDED “AS IS” AND ANY EXPRESS OR IMPLIED WARRANTIES,
 * INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY
 * AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE
 * AUTHOR BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY,
 * OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
 * SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
 * INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
 * CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
 * ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
 * POSSIBILITY OF SUCH DAMAGE.
 */

/**
 * Hook file for the Packet Insertion Gear service. Core includes every file
 * in etc/inc/plugins.inc.d/ and calls <basename>_services() and friends, so
 * this file must keep the name pig.inc.
 */

if (!defined('PIG_PIDFILE')) {
    /* /var/run/ospig.pid: the rc script's `name` is ospig, and the pid file is
     * named after it. A dash there is not a typo - see the script. */
    define('PIG_PIDFILE', '/var/run/ospig.pid');
}

/**
 * True when the service is switched on under Services -> Packet Insertion Gear.
 */
function pig_enabled()
{
    $model = new \OPNsense\Pig\Pig();

    return (string)$model->enabled === '1';
}

/**
 * Advertise the service so it appears in the service lists and can be
 * controlled through configd (see actions_pig.conf).
 */
function pig_services()
{
    $services = [];

    if (pig_enabled()) {
        $services[] = [
            'description' => gettext('Packet Insertion Gear'),
            'configd' => [
                'start' => ['pig start'],
                'stop' => ['pig stop'],
                'restart' => ['pig restart'],
            ],
            'name' => 'pig',
            'pidfile' => PIG_PIDFILE,
        ];
    }

    return $services;
}

/**
 * Offer the model to Configuration -> High Availability -> Settings for XMLRPC
 * synchronisation. Only the settings travel: the certificate files the tunnels
 * point at stay on the disk they were written to, so a synchronised peer needs
 * the same files at the same paths before it can bring a tunnel up.
 */
function pig_xmlrpc_sync()
{
    $result = [];
    $result['id'] = 'pig';
    $result['section'] = 'OPNsense.Pig';
    $result['description'] = gettext('Packet Insertion Gear');
    $result['services'] = ['pig'];

    return [$result];
}

/**
 * The tun devices this plugin names, for the interface assignment list.
 *
 * This hook is what makes a firewall rule for a tunnel possible, and it is the
 * only way to get one. Core builds the list of assignable devices from the
 * hardware interfaces plus whatever plugins return from a <name>_devices()
 * hook, and it drops every device whose leading letters are on its list of
 * virtual device types (interfaces_virtual_patterns() in interfaces.lib.inc)
 * from the hardware half. tun is on that list, so a tun device can only reach
 * the list through a hook - which is exactly how OpenVPN (ovpnc*, ovpns*) and
 * WireGuard (wg*) get theirs ruled. The names pig takes when it is not told
 * otherwise are tun0, tun1, ..., invisible here and renumbered whenever
 * anything else opens a tunnel first, so nothing can be written for them.
 *
 * Only named adapters are offered: an unnamed one is a tun device, and its name
 * is not known here, nor stable. A tunnel with an Interface name set becomes an
 * assignable device, and assigning it gives the tunnel a firewall rules tab.
 * The same rule keeps Configuration -> Interfaces -> Overview honest: core will
 * not let an IP type be configured on a device matching the pattern below,
 * which is right because pig owns the address on these devices.
 */
function pig_devices()
{
    $names = [];

    if (!pig_enabled()) {
        return [];
    }

    /*
     * The same shape the model masks and generate_config.py re-checks: the value
     * is read straight from the configuration database here, which may hold a
     * name written by an older plugin or by hand.
     */
    $usable = '/^[A-Za-z][A-Za-z0-9]{0,14}$/';
    $model = new \OPNsense\Pig\Pig();

    /*
     * The shared adapter claims its name before any tunnel does, as
     * generate_config.py does, so that a tunnel which repeats that name is the
     * one left unnamed. That is not a detail here: a tunnel left unnamed has no
     * adapter of its own, and is therefore the tunnel the shared device is for.
     */
    $shared = trim((string)$model->adapter_name);
    $shared_usable = $shared !== '' && preg_match($usable, $shared);

    /*
     * Whether any connect tunnel is left without an adapter of its own, which is
     * what decides if the shared device exists at all: a tunnel that sets a
     * tunnel address, an MTU or an interface name brings its own adapter, and
     * pig builds no shared one when no tunnel is left without (needsSharedAdapter
     * in pkg/controller/client.go). Naming every connect tunnel - the usual way
     * to get a rule per tunnel - is enough on its own to leave the shared device
     * uncreated, which is why offering it on the mere presence of a connect
     * tunnel would offer a device that never appears.
     */
    $shared_used = false;

    foreach ($model->tunnel->iterateItems() as $node) {
        if ((string)$node->enabled !== '1') {
            continue;
        }

        /*
         * The name this tunnel will actually get, by the same rules the
         * generator applies: a name the kernel would refuse, and a name already
         * claimed, both leave the tunnel unnamed.
         */
        $device = trim((string)$node->adapter_name);
        if ($device !== '' && (!preg_match($usable, $device) || isset($names[$device])
            || ($shared_usable && $device === $shared))) {
            $device = '';
        }

        if ((string)$node->direction === 'connect') {
            $own = $device !== '' || trim((string)$node->tunnel_address) !== ''
                || trim((string)$node->mtu) !== '';
            $shared_used = $shared_used || !$own;
        }

        if ($device === '') {
            continue;
        }
        $description = (string)$node->description;
        $names[$device] = [
            'descr' => sprintf('%s (pig %s %s)', $device, (string)$node->direction, (string)$node->name),
            'ifdescr' => $description,
            'name' => $device,
        ];
    }

    if ($shared_usable && $shared_used && !isset($names[$shared])) {
        $names[$shared] = [
            'descr' => sprintf('%s (pig shared adapter)', $shared),
            'ifdescr' => '',
            'name' => $shared,
        ];
    }

    if (empty($names)) {
        return [];
    }

    /*
     * Exact names, not a prefix: a prefix would extend the "no IP configuration
     * on a tunnel interface" rule to every device that happens to start the same
     * way, and these names are chosen by the operator, not by this plugin.
     */
    return [[
        'function' => 'pig_prepare',
        'typedescr' => gettext('Packet Insertion Gear'),
        'configurable' => false,
        'pattern' => '^(' . implode('|', array_map('preg_quote', array_keys($names))) . ')$',
        'type' => 'pig',
        'volatile' => true,
        'reload' => false,
        'names' => $names,
    ]];
}

/**
 * Registration function core calls while configuring interfaces, once per
 * device named above. Deliberately does nothing: the devices belong to the pig
 * daemon, which creates them when it starts and destroys them when it exits, so
 * the only thing a call here could usefully do is start a service that the
 * operator controls. Reopening the tunnels on every interface apply would drop
 * every tunnel on the box to rename one of them, and 'reload' => false above
 * keeps the call away from the interface reload path as well.
 */
function pig_prepare($device)
{
}
