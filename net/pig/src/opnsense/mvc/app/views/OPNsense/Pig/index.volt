{#

Copyright (C) 2026 Laszlo Soos
All rights reserved.

Redistribution and use in source and binary forms, with or without modification,
are permitted provided that the following conditions are met:

1.  Redistributions of source code must retain the above copyright notice,
    this list of conditions and the following disclaimer.

2.  Redistributions in binary form must reproduce the above copyright notice,
    this list of conditions and the following disclaimer in the documentation
    and/or other materials provided with the distribution.

THIS SOFTWARE IS PROVIDED “AS IS” AND ANY EXPRESS OR IMPLIED WARRANTIES,
INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY
AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE
AUTHOR BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY,
OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
POSSIBILITY OF SUCH DAMAGE.

#}

<ul class="nav nav-tabs" data-tabs="tabs" id="maintabs">
    <li class="active"><a data-toggle="tab" href="#general">{{ lang._('Settings') }}</a></li>
    <li><a data-toggle="tab" href="#tunnels">{{ lang._('Tunnels') }}</a></li>
</ul>

<div class="tab-content content-box">
    <div class="tab-pane fade in active" id="general" style="padding-bottom: 1.5em;">
        {{ partial("layout_partials/base_form",['fields':generalForm,'id':'frm_pig_settings'])}}
    </div>
    <div id="tunnels" class="tab-pane fade in">
        {{ partial('layout_partials/base_bootgrid_table', formGridTunnel) }}
    </div>
</div>

{{ partial("layout_partials/base_dialog",['fields':formDialogEditTunnel,
    'id': formGridTunnel['edit_dialog_id'], 'label':lang._('Edit tunnel')])}}
{{ partial('layout_partials/base_apply_button', {
    'data_endpoint': '/api/pig/service/reconfigure',
    'data_service_widget': 'pig'}) }}

<script>
    $( document ).ready(function() {
        var data_get_map = {'frm_pig_settings':"/api/pig/general/get"};
        mapDataToFormUI(data_get_map).done(function(data){
            formatTokenizersUI();
            $('.selectpicker').selectpicker('refresh');
        });

        $("#{{formGridTunnel['table_id']}}").UIBootgrid({
            'search': '/api/pig/tunnel/search_tunnel',
            'get': '/api/pig/tunnel/get_tunnel/',
            'set': '/api/pig/tunnel/set_tunnel/',
            'add': '/api/pig/tunnel/add_tunnel/',
            'del': '/api/pig/tunnel/del_tunnel/',
            'toggle': '/api/pig/tunnel/toggle_tunnel/'
        });

        $("#reconfigureAct").SimpleActionButton({
            onPreAction: function() {
                const dfObj = $.Deferred();
                saveFormToEndpoint("/api/pig/general/set", 'frm_pig_settings', function () {
                    dfObj.resolve();
                }, true, function () {
                    dfObj.reject();
                });
                return dfObj;
            }
        });

        updateServiceControlUI('pig');
    });
</script>
