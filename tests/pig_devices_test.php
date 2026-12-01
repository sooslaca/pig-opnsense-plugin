<?php

/*
 * Offline test for the pig_devices() hook, the one part of the plugin that has
 * to agree with OPNsense core.
 *
 * A firewall rule for a tunnel is only possible through this hook: core hides
 * every device whose leading letters name a virtual device type, tun included,
 * so a tun device reaches Interfaces -> Assignments only when a plugin returns
 * it from <name>_devices(). That makes the shape of the return value a contract
 * with core (plugins_devices() in etc/inc/plugins.inc, list_assign_options.php,
 * interface_configure() in etc/inc/interfaces.inc), and none of it needs
 * OPNsense to test - only the model, which is stubbed here.
 *
 * Run: php tests/pig_devices_test.php
 */

namespace OPNsense\Pig {

    /*
     * Stub of the generated model. Real fields are SimpleField objects that turn
     * into strings when cast, and iterateItems() is keyed by uuid; both are what
     * pig_devices() relies on, so strings and uuid keys are what this gives it.
     */
    class StubNode
    {
        public $enabled;
        public $name;
        public $direction;
        public $adapter_name;
        public $description;
        public $tunnel_address;
        public $mtu;

        public function __construct($fields)
        {
            $this->enabled = $fields['enabled'] ?? '1';
            $this->name = $fields['name'] ?? 'tunnel';
            $this->direction = $fields['direction'] ?? 'connect';
            $this->adapter_name = $fields['adapter_name'] ?? '';
            $this->description = $fields['description'] ?? '';
            $this->tunnel_address = $fields['tunnel_address'] ?? '';
            $this->mtu = $fields['mtu'] ?? '';
        }
    }

    class StubTunnel
    {
        private $rows;

        public function __construct($rows)
        {
            $this->rows = $rows;
        }

        public function iterateItems()
        {
            $items = [];
            foreach ($this->rows as $index => $row) {
                $items['uuid-' . $index] = new StubNode($row);
            }
            return $items;
        }
    }

    class Pig
    {
        /* The database this instance stands for, set by the test per case. */
        public static $fixture = [
            'enabled' => '1',
            'adapter_name' => '',
            'tunnels' => [],
        ];

        public $enabled;
        public $adapter_name;
        public $tunnel;

        public function __construct()
        {
            $this->enabled = self::$fixture['enabled'];
            $this->adapter_name = self::$fixture['adapter_name'];
            $this->tunnel = new StubTunnel(self::$fixture['tunnels']);
        }
    }
}

namespace {

    /*
     * gettext() comes from the PHP gettext extension, which a build machine may
     * not have; on a router it is there and translations are beside the point.
     */
    if (!function_exists('gettext')) {
        function gettext($text)
        {
            return $text;
        }
    }

    require_once __DIR__ . '/../net/pig/src/etc/inc/plugins.inc.d/pig.inc';

    $failures = [];
    $checks = 0;

    function check($ok, $message)
    {
        global $failures, $checks;
        $checks++;
        if (!$ok) {
            $failures[] = $message;
        }
    }

    function fixture($tunnels, $enabled = '1', $shared = '')
    {
        \OPNsense\Pig\Pig::$fixture = [
            'enabled' => $enabled,
            'adapter_name' => $shared,
            'tunnels' => $tunnels,
        ];
    }

    /** Names offered by the hook, as a plain list. */
    function offered()
    {
        $names = [];
        foreach (pig_devices() as $group) {
            foreach (array_keys($group['names']) as $name) {
                $names[] = $name;
            }
        }
        sort($names);
        return $names;
    }

    /** The single group core expects, or null when nothing is offered. */
    function group()
    {
        $groups = pig_devices();
        return count($groups) === 1 ? $groups[0] : null;
    }

    // ---- nothing to offer -------------------------------------------------

    fixture([]);
    check(pig_devices() === [], 'no tunnel must offer nothing, not an empty group');

    fixture([['name' => 'plain']]);
    check(pig_devices() === [], 'a tunnel without an interface name is a tun device, '
        . 'which is neither known here nor stable');

    fixture([['name' => 'hub', 'direction' => 'listen', 'adapter_name' => 'pighub']], '0');
    check(pig_devices() === [], 'a stopped service must not offer devices it did not create');

    // ---- one named tunnel -------------------------------------------------

    fixture([['name' => 'hub', 'direction' => 'listen', 'adapter_name' => 'pighub',
              'description' => 'office hub']]);
    $group = group();
    check($group !== null, 'exactly one group is offered for one named tunnel');
    if ($group !== null) {
        check(array_keys($group['names']) === ['pighub'], 'the named tunnel is offered by name');
        check($group['names']['pighub']['name'] === 'pighub', 'the name entry repeats the device name');
        check(strpos($group['names']['pighub']['descr'], 'pighub') === 0,
            'the description starts with the device, which is what the port list shows');
        check($group['names']['pighub']['ifdescr'] === 'office hub',
            'the interface description carries the tunnel description');
        /* The contract with core, field by field. */
        check($group['configurable'] === false,
            'configurable must be false: pig sets the address, and core rejects an IP type otherwise');
        check($group['volatile'] === true, 'a tun device does not outlive the daemon, so volatile');
        check($group['reload'] === false, 'reload must be false: an interface apply may not reopen tunnels');
        check($group['function'] === 'pig_prepare' && function_exists('pig_prepare'),
            'the registration function must exist, core calls it by name');
        check($group['type'] === 'pig' && $group['typedescr'] !== '', 'the group must be identified');
        /* pattern is wrapped in slashes by core, so it must not carry its own. */
        check(strpos($group['pattern'], '/') === false, 'pattern must not contain a delimiter');
        check(preg_match('/' . $group['pattern'] . '/', 'pighub') === 1, 'pattern matches the device');
        check(preg_match('/' . $group['pattern'] . '/', 'pighubx') === 0,
            'pattern must not match a longer name: it decides which devices may not carry an IP');
        check(preg_match('/' . $group['pattern'] . '/', 'pig') === 0, 'and not a shorter one either');
        check(preg_match('/' . $group['pattern'] . '/', 'tun0') === 0, 'and not a tun device');
    }

    // ---- the shared adapter ----------------------------------------------

    fixture([['name' => 'dial', 'direction' => 'connect']], '1', 'pigshare');
    check(offered() === ['pigshare'], 'the shared adapter alone is offered when a connect tunnel takes it');

    fixture([['name' => 'hub', 'direction' => 'listen', 'adapter_name' => 'pighub']], '1', 'pigshare');
    check(offered() === ['pighub'],
        'a listen tunnel always carries its own adapter, so the shared name is not offered for it');

    /*
     * The shared adapter exists only while some connect tunnel still needs one,
     * and these are the three fields that give a tunnel an adapter of its own.
     * Offering the shared name past this point would offer a device pig never
     * creates, which the operator could assign and then find no traffic on.
     */
    foreach ([
        'adapter_name' => 'pig0',
        'tunnel_address' => '10.66.0.2/24',
        'mtu' => '1420',
    ] as $field => $value) {
        fixture([['name' => 'dial', 'direction' => 'connect', $field => $value]], '1', 'pigshare');
        check(offered() === ($field === 'adapter_name' ? ['pig0'] : []),
            "'$field' alone gives a connect tunnel an adapter of its own, so no shared adapter is made");
    }

    fixture([
        ['name' => 'named', 'direction' => 'connect', 'adapter_name' => 'pig0'],
        ['name' => 'shared', 'direction' => 'connect'],
    ], '1', 'pigshare');
    check(offered() === ['pig0', 'pigshare'],
        'one tunnel taking the shared adapter is enough for it to exist beside a named one');

    fixture([['name' => 'dial', 'direction' => 'connect', 'adapter_name' => 'pigshare']], '1', 'pigshare');
    check(offered() === ['pigshare'], 'a tunnel claiming the shared name does not list it twice');

    fixture([['name' => 'dial', 'direction' => 'connect', 'adapter_name' => 'has-dash']], '1', 'pigshare');
    check(offered() === ['pigshare'],
        'a tunnel whose name the kernel would refuse is left unnamed, which leaves it needing the shared adapter');

    // ---- names this plugin will not promise ------------------------------

    /* The model masks the same shape; this is the second look, because the value
     * is read from the configuration database, which can hold anything. */
    foreach (['9lives', 'has-dash', 'has_dash', '', 'way_too_long_for_if_namex', 'up.percent'] as $bad) {
        if ($bad === '') {
            continue;
        }
        fixture([['name' => 't', 'adapter_name' => $bad]]);
        check(offered() === [], "'$bad' is not a name to offer the kernel");
    }

    fixture([
        ['name' => 'first', 'adapter_name' => 'pig0'],
        ['name' => 'second', 'adapter_name' => 'pig0'],
    ]);
    check(offered() === ['pig0'], 'one name claimed twice is offered once, not twice');

    fixture([
        ['name' => 'off', 'adapter_name' => 'pigoff', 'enabled' => '0'],
        ['name' => 'on', 'adapter_name' => 'pigon'],
    ]);
    check(offered() === ['pigon'], 'a disabled tunnel does not reserve its name');

    fixture([['name' => 't', 'adapter_name' => '  pig0  ']]);
    check(offered() === ['pig0'], 'spaces around a name are not part of it');

    // ---- result ----------------------------------------------------------

    if ($failures !== []) {
        foreach ($failures as $failure) {
            printf("FAIL: %s\n", $failure);
        }
        printf("%d of %d checks failed\n", count($failures), $checks);
        exit(1);
    }
    printf("ok   pig_devices: %d checks\n", $checks);
}
