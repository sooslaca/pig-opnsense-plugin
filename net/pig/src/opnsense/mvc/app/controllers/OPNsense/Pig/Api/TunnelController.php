<?php

/*
 * Copyright (C) 2026 Laszlo Soos
 * All rights reserved.
 *
 * Redistribution and use in source and binary forms, with or without
 * modification, are permitted provided that the following conditions are met:
 *
 * 1. Redistributions of source code must retain the above copyright notice,
 *    this list of conditions and the following disclaimer.
 *
 * 2. Redistributions in binary form must reproduce the above copyright
 *    notice, this list of conditions and the following disclaimer in the
 *    documentation and/or other materials provided with the distribution.
 *
 * THIS SOFTWARE IS PROVIDED ``AS IS'' AND ANY EXPRESS OR IMPLIED WARRANTIES,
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

namespace OPNsense\Pig\Api;

use OPNsense\Base\ApiMutableModelControllerBase;

class TunnelController extends ApiMutableModelControllerBase
{
    protected static $internalModelClass = '\OPNsense\Pig\Pig';
    protected static $internalModelName = 'tunnel';

    /**
     * Search tunnels
     * @return array the list of tunnels
     * @throws \ReflectionException
     */
    public function searchTunnelAction()
    {
        return $this->searchBase(
            'tunnel',
            [
                'enabled',
                'name',
                'direction',
                'proto',
                'listen_address',
                'listen_port',
                'connect_address',
                'connect_port',
                'tunnel_address',
                'adapter_name',
                'description'
            ]
        );
    }

    /**
     * Retrieve single tunnel or an empty template when no uuid is given
     * @param string|null $uuid tunnel uuid
     * @return array
     * @throws \ReflectionException
     */
    public function getTunnelAction($uuid = null)
    {
        return $this->getBase('tunnel', 'tunnel', $uuid);
    }

    /**
     * Add tunnel
     * @return array
     * @throws \ReflectionException
     * @throws \Exception
     */
    public function addTunnelAction()
    {
        return $this->addBase('tunnel', 'tunnel');
    }

    /**
     * Update tunnel by uuid
     * @param string $uuid tunnel uuid
     * @return array
     * @throws \ReflectionException
     * @throws \Exception
     */
    public function setTunnelAction($uuid)
    {
        return $this->setBase('tunnel', 'tunnel', $uuid);
    }

    /**
     * Delete tunnel by uuid
     * @param string $uuid tunnel uuid
     * @return array
     * @throws \ReflectionException
     * @throws \Exception
     */
    public function delTunnelAction($uuid)
    {
        return $this->delBase('tunnel', $uuid);
    }

    /**
     * Toggle tunnel by uuid
     * @param string $uuid tunnel uuid
     * @return array
     * @throws \ReflectionException
     * @throws \Exception
     */
    public function toggleTunnelAction($uuid)
    {
        return $this->toggleBase('tunnel', $uuid);
    }
}
