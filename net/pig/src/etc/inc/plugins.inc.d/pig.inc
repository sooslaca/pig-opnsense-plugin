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
