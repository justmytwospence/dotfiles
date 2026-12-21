"""Behavioral tests for the actual Rex navigation actions, with no live server."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'dot_config/rex/init.lua.tmpl'

# The action and each subprocess receive separate Rex facades. The latter runs
# the embedded helper itself, not a canned approximation of its results.
HARNESS = r'''
local actions, bindings, warnings, focused, selections = {}, {}, {}, {}, {}
local hosts, aliases, default = {}, {}, 'local'
local failures, executions, attachments, inspections, performs = {}, {}, {}, {}, {}
local before_focus, helper_transform, response_transform, helper_error
local function check_failure(method, host, id)
  local failure = failures[host .. ':' .. method .. ':' .. (id or '')]
  if failure then return nil, failure end
  return true
end
local function api(host)
  local a = {}
  a.call = function(method, args)
    assert(method == 'server.status', 'unexpected API method: ' .. tostring(method))
    local ok, err = check_failure('server.status', host)
    if not ok then return nil, err end
    return { host_id = hosts[host].id }
  end
  local session = {
    list = function()
      local ok, err = check_failure('session.list', host)
      if not ok then return nil, err end
      local sessions = {}
      for _, s in ipairs(hosts[host].sessions) do sessions[#sessions+1] = {session_id=s.id} end
      return {sessions=sessions}
    end,
    view = function(args)
      local ok, err = check_failure('session.view', host, args.session_id)
      if not ok then return nil, err end
      for _, s in ipairs(hosts[host].sessions) do
        if s.id == args.session_id then return s.view end
      end
      return nil, 'session not found'
    end,
    focus_block = function(args)
      local ok, err = check_failure('session.focus_block', host, args.block_id)
      if not ok then return nil, err end
      focused[#focused+1] = {host=host, session_id=args.session_id, block_id=args.block_id}
      return {}
    end,
  }
  local status = a.call
  a.call = function(method, args)
    if method == 'server.status' then return status(method, args) end
    if method == 'session.attach_all' then
      assert(args.event_scope == 'session')
      attachments[#attachments+1] = host
      return {}
    end
    if method == 'client.inspect' then
      inspections[#inspections+1] = {host=host, id=args.client_id}
      local ok, err = check_failure(method, host, args.client_id)
      if not ok then return nil, err end
      for _, client in ipairs(hosts[host].clients) do
        if client.client_id == args.client_id then return {client=client} end
      end
      return nil, 'client not found'
    end
    if method == 'client.list' then
      local ok, err = check_failure(method, host)
      if not ok then return nil, err end
      return {clients=hosts[host].clients}
    end
    if method == 'client.perform' then
      performs[#performs+1] = {host=host, args=vim.deepcopy(args)}
      assert(args.action == 'session.select' and args.origin == 'key' and args.timeout_ms == 1000)
      local ok, err = check_failure(method, host, args.client_id)
      if not ok then return nil, err end
      local found_client, found_session = false, false
      for _, client in ipairs(hosts[host].clients) do
        if client.client_id == args.client_id then found_client = true end
      end
      for _, s in ipairs(hosts[host].sessions) do
        if s.id == args.args.session_id then found_session = true end
      end
      assert(found_client and found_session, 'selection must belong to destination host')
      selections[#selections+1] = {host=host, client_id=args.client_id,
        session_id=args.args.session_id, window_id=args.args.window_id}
      return {}
    end
    local name = method:match('^session%.(.+)$')
    assert(name and session[name], 'unexpected helper API: '..tostring(method))
    return session[name](args or {})
  end
  a.block = {call = function(creator, method, args)
    assert(creator == 'com.superlogical.terminal' and method == 'program_status')
    local ok, err = check_failure('program_status', host, args.block_id)
    if not ok then return nil, err end
    for _, s in ipairs(hosts[host].sessions) do
      if s.id == args.session_id and s.records[args.block_id] then
        return {records=s.records[args.block_id]}
      end
    end
    return nil, 'block not found'
  end}
  return a
end
local rex = {
  bind = function(key, name) bindings[key] = name end,
  mode = function() end,
  host = function(def) assert(def.label == 'nuc') end,
  action = function(def) assert(type(def) == 'table'); actions[def.name] = def end,
  call = function(method, args)
    assert(method == 'server.status', 'parent attempted '..tostring(method))
    return api(default).call(method, args)
  end,
  client = {queue = function() error('parent must not queue selection') end},
  log = function(level, message) warnings[#warnings+1] = {level, message} end,
  json = {encode=vim.json.encode, decode=vim.json.decode, null=vim.NIL},
}
rex.exec = function(argv, opts)
  assert(type(argv) == 'table' and type(opts) == 'table')
  local source, payload
  for i, arg in ipairs(argv) do
    if arg == '-e' then source = argv[i+1] end
    if arg == '--args' then payload = vim.json.decode(argv[i+1]) end
  end
  assert(type(source) == 'string' and type(payload) == 'table')
  executions[#executions+1] = {argv=argv, opts=opts, op=payload.op}
  if failures.transport == payload.op then return nil, 'transport failure' end
  if failures.timeout == payload.op then return {timed_out=true, code=0, stdout=''} end
  if failures.exit == payload.op then return {code=1, stdout='', stderr='failed'} end
  if failures.json == payload.op then return {code=0, stdout='not json'} end
  if payload.op == 'focus' and before_focus then before_focus(payload) end
  local child = api('local')
  child.args = payload
  child.json = {encode=vim.json.encode, decode=vim.json.decode, null=vim.NIL}
  child.servers = function() local t = {}; for label in pairs(aliases) do t[#t+1]=label end; return t end
  child.server = function(label) return api(assert(aliases[label], label)) end
  local env = setmetatable({rex=child}, {__index=_G})
  if helper_transform then source = helper_transform(source) end
  local chunk, err = loadstring(source, 'embedded-helper')
  assert(chunk, err)
  setfenv(chunk, env)
  local ok, result = pcall(chunk)
  if not ok then helper_error=tostring(result); return {code=1, stdout='', stderr=helper_error} end
  if response_transform then result = response_transform(payload.op, result) end
  return {code=0, stdout=vim.json.encode(result), stderr=''}
end
local function pane(id, state, timestamp)
  return {id=id, records=state and {{id='root', state=state, updated_at=timestamp or '2026-01-01T00:00:00Z'}} or {}}
end
local function host(name, id, session, panes)
  local blocks, records = {}, {}
  for _, p in ipairs(panes) do
    blocks[#blocks+1] = {block_id=p.id, creator_name=p.creator or 'com.superlogical.terminal'}
    records[p.id] = p.records
  end
  local layer = {layer_id='layer', kind='tiled', bounds={0,0,1,1}, layout={rect={0,0,1,1}}, blocks=blocks}
  local view = {revision=1, session_id=session, active_window_id='w-'..session,
    windows={{window_id='w-'..session, focused_block_id=panes[1] and panes[1].id, layers={layer}}}}
  local s = {id=session, view=view, records=records}
  local clients = {}
  for _, client_id in ipairs(name == 'local' and {'client-1', 'one', 'two'} or {name..'-client'}) do
    clients[#clients+1] = {client_id=client_id, info={kind='app', label='device', platform='macOS', name='Rex'}}
  end
  hosts[name] = {id=id, sessions={s}, clients=clients}
  return s, layer
end
local function invoke(name, block, client, session)
  return assert(actions[name], name).run({client_id=client or 'client-1', session_id=session or 's', block_id=block}, {})
end
local function expect(name, current, destination, client, session, destination_host)
  local before, qb = #focused, #selections
  local result = invoke(name, current, client, session)
  if destination then
    assert(result.moved == true and #focused == before+1 and #selections == qb+1, vim.inspect(result))
    local f, q = focused[#focused], selections[#selections]
    assert(f.block_id == destination and (not destination_host or f.host == destination_host), vim.inspect(f))
    assert(q.host == f.host and q.session_id == f.session_id and q.window_id == 'w-'..f.session_id, vim.inspect(q))
  else
    assert(result.moved == false and #focused == before and #selections == qb, vim.inspect(result))
  end
end
local function fails(fn, fragment)
  local ok, err = pcall(fn)
  assert(not ok, 'expected failure')
  if fragment then assert(tostring(err):find(fragment, 1, true), tostring(err)) end
end
'''


@unittest.skipUnless(shutil.which('nvim') and shutil.which('chezmoi'),
                     'chezmoi and Neovim are required for Rex Lua behavioral tests')
class RexNavigation(unittest.TestCase):
    def run_lua(self, body):
        with tempfile.TemporaryDirectory(prefix='rex navigation ') as tmp:
            script = Path(tmp) / 'test.lua'
            config = Path(tmp) / 'chezmoi.toml'
            config.write_text('[data]\nhost = "mac-pro"\nrole = "pro"\nextras = ""\n')
            env = {**os.environ, 'HOME': tmp, 'XDG_CONFIG_HOME': tmp + '/config',
                   'XDG_DATA_HOME': tmp + '/data', 'XDG_STATE_HOME': tmp + '/state'}
            rendered = subprocess.check_output([
                'chezmoi', '--config', str(config), '--source', str(ROOT),
                'execute-template', '--file', str(SOURCE),
            ], env=env, text=True)
            script.write_text(HARNESS + '\n' + rendered + '\n' + body + "\nvim.cmd('qa!')\n")
            result = subprocess.run(['nvim', '--headless', '-u', 'NONE', '-n', '-l', str(script)],
                                    env=env, capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_registration_and_priority(self):
        self.run_lua(r'''
assert(bindings['ctrl+b>enter'] == 'next_program')
assert(bindings['ctrl+b>ctrl+enter'] == 'next_attention')
assert(actions.next_program.title == 'Next Program by Priority' and actions.next_program.category == 'Navigation')
assert(actions.next_attention.title == 'Next Attention Needed' and actions.next_attention.category == 'Navigation')
host('local','h','s',{pane('a','working'),pane('b','done'),pane('c','blocked'),pane('d','error'),pane('e','idle')})
expect('next_program','a','c')
expect('next_program','c','b')
expect('next_program','b','d')
expect('next_program','d','e')
expect('next_attention','e',nil)
''')

    def test_sampling_shared_history_and_rearming(self):
        self.run_lua(r'''
local s = host('local','h','s',{pane('a','working'),pane('b','blocked'),pane('c','working')})
expect('next_attention','a','b')
-- A selection is not an observation; invoking again from a still chooses b.
expect('next_attention','a','b')
expect('next_program','b','c')
expect('next_attention','c',nil)
s.records.b[1].updated_at = '2026-01-01T00:00:01Z'
expect('next_attention','c','b')
expect('next_attention','b',nil)
''')

    def test_fallback_order_and_independent_clients(self):
        self.run_lua(r'''
host('local','h','s',{pane('a','idle'),pane('b','working'),pane('c','idle')})
expect('next_program','a','b','one')
expect('next_program','b','c','one')
expect('next_program','c','a','one')
expect('next_program','a','b','two')
expect('next_program','a','b','one')
''')

    def test_multiple_records_acknowledged_together(self):
        self.run_lua(r'''
local s = host('local','h','s',{pane('a','working'),pane('b','blocked'),pane('c','done')})
s.records.b = {{id='root',state='blocked',updated_at='t1'}, {id='child',state='error',updated_at='t2'}}
expect('next_attention','a','b')
expect('next_attention','b','c')
expect('next_attention','c',nil)
s.records.b[2].updated_at='t3'
expect('next_attention','c','b')
''')

    def test_empty_unknown_and_excluded_panes(self):
        self.run_lua(r'''
local s, layer = host('local','h','s',{pane('a','working'),pane('empty'),pane('unknown','future'),pane('other','blocked'),pane('floating','blocked')})
layer.blocks[4].creator_name='other.creator'
local floating=table.remove(layer.blocks,5)
s.view.windows[1].layers[2]={layer_id='float',kind='floating',state='minimized',bounds={0,0,1,1},layout={rect={0,0,1,1}},blocks={floating}}
-- Detached is in the record store only, not the view.
s.records.detached={{id='root',state='blocked',updated_at='t'}}
expect('next_program','a',nil)
expect('next_attention','a',nil)
s.view.windows={}
expect('next_program','a',nil)
''')

    def test_host_identity_aliases_and_current_not_background_focus(self):
        self.run_lua(r'''
host('local','local-id','s',{pane('same','working'),pane('l','working')})
host('remote','remote-id','s',{pane('same','blocked')})
aliases.z='local'; aliases.nuc='remote'; aliases.duplicate='remote'
expect('next_attention','same','same',nil,'s','remote')
expect('next_attention','same','same',nil,'s','remote')
''')

    def test_offline_host_keeps_history_and_successful_scan_prunes(self):
        self.run_lua(r'''
host('local','local-id','s',{pane('a','working'),pane('l','working')})
local r = host('remote','remote-id','r',{pane('b','blocked')})
aliases.nuc='remote'
expect('next_attention','a','b',nil,'s','remote')
default='remote'; expect('next_attention','b',nil,nil,'r')
default='local'; failures['remote:session.list:']='offline'
expect('next_program','a','l')
assert(#warnings > 0 and warnings[#warnings][1] == 'warn')
failures['remote:session.list:']=nil
expect('next_attention','a',nil)
-- A successful scan with the pane absent discards its acknowledgement.
r.view.windows={}; expect('next_attention','a',nil)
r.view.windows={{window_id='w-r', layers={{layer_id='layer',kind='tiled',bounds={0,0,1,1},layout={rect={0,0,1,1}},blocks={{block_id='b',creator_name='com.superlogical.terminal'}}}}}}
expect('next_attention','a','b',nil,'s','remote')
''')

    def test_failures_and_inventory_immutability(self):
        self.run_lua(r'''
local s = host('local','h','s',{pane('a','working'),pane('b','blocked')})
local snapshot = vim.deepcopy(s)
fails(function() actions.next_program.run({session_id='s',block_id='a'}, {}) end, 'Rex navigation requires an attached app client')
failures['local:session.list:']='unavailable'
fails(function() invoke('next_program','a') end, 'Rex navigation:')
failures['local:session.list:']=nil
s.records.b[1].updated_at=nil
fails(function() invoke('next_program','a') end)
s.records.b[1].updated_at='2026-01-01T00:00:00Z'
failures['local:session.focus_block:b']='gone'
fails(function() invoke('next_program','a') end)
assert(#performs == 0 and #selections == 0)
failures['local:session.focus_block:b']=nil
failures['local:client.perform:client-1']='refused'
fails(function() invoke('next_program','a') end)
assert(#performs == 1 and #selections == 0)
assert(vim.deep_equal(snapshot,s), 'inventory was mutated')
''')

    def test_disappeared_pane_is_skipped(self):
        self.run_lua(r'''
host('local','h','s',{pane('a','working'),pane('b','blocked'),pane('c','done')})
failures['local:program_status:b']='block not found'
expect('next_attention','a','c')
''')

    def test_forwarding_retains_home_inventory_and_history(self):
        self.run_lua(r'''
local local_session = host('local','mac','s',{pane('a','blocked'),pane('b','working')})
host('remote','nuc','r',{pane('c','working')})
aliases.nuc='remote'
-- Acknowledging a locally persists when the selected server is forwarded.
expect('next_attention','a',nil)
default='remote'
expect('next_attention','c',nil,nil,'r')
local_session.records.a[1].updated_at='new report'
expect('next_attention','c','a',nil,'r','local')
default='local'
expect('next_attention','a',nil)
''')

    def test_transport_contract_and_failures(self):
        self.run_lua(r'''
local s = host('local','h','s',{pane('a','working'),pane('b','blocked')})
expect('next_attention','a','b')
assert(#executions == 2 and executions[1].op == 'inventory' and executions[2].op == 'focus')
for _, call in ipairs(executions) do
  local argv, opts = call.argv, call.opts
  assert(argv[1]:find('Rex Server.app', 1, true) and argv[1]:find(' ', 1, true))
  assert(argv[2] == '--autostart=false' and argv[3] == '-S')
  assert(argv[4]:find(' ', 1, true) and argv[5] == '--timeout' and argv[6] == '2s')
  assert(opts.env.REX_SERVER == false and opts.env.REX_SESSION == false)
  assert(opts.env.REX_BLOCK == false and opts.env.REX_CLIENT == false)
  assert(opts.timeout == (call.op == 'inventory' and 5 or 3))
end
assert(#attachments == 2, 'subscriptions belong to helper connections')
expect('next_attention','b',nil)
assert(#executions == 3 and executions[3].op == 'inventory')
for _, kind in ipairs({'transport','timeout','exit','json'}) do
  for _, op in ipairs({'inventory','focus'}) do
    failures[kind]=op
    local start, q = #executions, #selections
    fails(function() invoke('next_program','a') end, 'Rex navigation:')
    assert(#executions == start + (op == 'focus' and 2 or 1), 'must not retry')
    assert(#selections == q)
    failures[kind]=nil
  end
end
''')

    def test_focus_revalidates_host_and_placement(self):
        self.run_lua(r'''
host('local','mac','s',{pane('a','working')})
local remote = host('remote','nuc','r',{pane('b','blocked')})
host('replacement','other','r',{pane('b','blocked')})
aliases.nuc='remote'
before_focus=function() aliases.nuc='replacement' end
fails(function() invoke('next_attention','a') end, 'Rex navigation:')
assert(#focused == 0 and #performs == 0 and #executions == 2)
aliases.nuc='remote'
before_focus=function()
  remote.view.windows[1].window_id='new-window'
end
local result = invoke('next_attention','a')
assert(result.moved and focused[#focused].block_id == 'b')
assert(selections[#selections].window_id == 'new-window')
''')

    def test_actual_embedded_source_and_parent_validation(self):
        self.run_lua(r'''
host('local','h','s',{pane('a','working'),pane('b','blocked')})
helper_transform=function(source)
  local changed, count = source:gsub('unknown operation', 'modified helper marker')
  assert(count == 1)
  return 'error("helper changed", 0)\n' .. changed
end
fails(function() invoke('next_program','a') end, 'Rex navigation:')
assert(#executions == 1 and #selections == 0)
helper_transform=nil
for _, mutate in ipairs({
  function(r) r.targets={key='not an array'} end,
  function(r) r.scanned_hosts={key='bad'} end,
  function(r) r.targets[1].session_id=nil end,
  function(r) r.targets[1].records[1].updated_at=nil end,
}) do
  response_transform=function(op, r) if op == 'inventory' then mutate(r) end; return r end
  fails(function() invoke('next_program','a') end, 'Rex navigation:')
  assert(#selections == 0)
end
response_transform=function(op, r) if op == 'focus' then r.host_id='wrong' end; return r end
fails(function() invoke('next_program','a') end, 'Rex navigation:')
assert(#selections == 1)
''')

    def test_optional_null_arrays_are_empty(self):
        self.run_lua(r'''
local s = host('local','h','s',{pane('a','working'),pane('b','blocked')})
s.records.b=vim.NIL
expect('next_program','a',nil)
s.view.windows=vim.NIL
expect('next_program','a',nil)
''')

    def test_additional_host_failure_does_not_publish_partial_inventory(self):
        self.run_lua(r'''
host('local','mac','s',{pane('a','working'),pane('local-target','done')})
host('remote','nuc','r',{pane('remote-first','blocked'),pane('remote-bad','blocked')})
aliases.nuc='remote'
failures['remote:program_status:remote-bad']='connection lost'
expect('next_attention','a','local-target')
assert(#warnings > 0)
failures['remote:program_status:remote-bad']=nil
expect('next_attention','a','remote-first',nil,'s','remote')
''')

    def test_manual_intermediate_visit_is_not_sampled(self):
        self.run_lua(r'''
host('local','h','s',{pane('a','working'),pane('b','blocked'),pane('c','working')})
expect('next_attention','a','b')
-- A user may visit b manually, but there was no action invocation there.
expect('next_attention','c','b')
''')

    def test_malformed_and_disappeared_inventory_and_focus(self):
        self.run_lua(r'''
local s = host('local','h','s',{pane('a','working'),pane('b','blocked')})
failures['local:server.status:']='offline'
fails(function() invoke('next_program','a') end, 'Rex navigation:')
assert(#executions == 0)
failures['local:server.status:']=nil
s.view.windows={invalid='key'}
fails(function() invoke('next_program','a') end, 'Rex navigation:')
s.view.windows={{window_id='w-s',layers={{kind='tiled',blocks={
  {block_id='a',creator_name='com.superlogical.terminal'},
  {block_id='b',creator_name='com.superlogical.terminal'},
}}}}}
s.records.b[1].id=123
fails(function() invoke('next_program','a') end, 'Rex navigation:')
s.records.b[1].id=nil
expect('next_attention','a','b')
s.records.b[1].id='root'
before_focus=function() s.view.windows={} end
local calls, q = #executions, #selections
fails(function() invoke('next_attention','a') end, 'Rex navigation:')
assert(#executions == calls+2 and #selections == q)
''')

    def test_disappeared_error_codes_and_unsupported_method(self):
        self.run_lua(r'''
local s = host('local','h','s',{pane('a','working'),pane('b','blocked'),pane('c','done')})
failures['local:program_status:b']='gone (status=404 code=not_found)'
expect('next_attention','a','c')
failures['local:session.view:s']='gone (status=404 code=session_not_found)'
expect('next_attention','a',nil)
failures['local:session.view:s']=nil
failures['local:program_status:b']='method not found (status=404 code=method_not_found)'
fails(function() invoke('next_attention','a') end, 'Rex navigation:')
failures['local:program_status:b']='block not found (status=403 code=forbidden)'
fails(function() invoke('next_attention','a') end, 'Rex navigation:')
failures['local:program_status:b']='block not found'
expect('next_attention','a','c')
''')

    def test_unsupported_method_on_remote_warns_and_is_not_scanned(self):
        self.run_lua(r'''
host('local','mac','s',{pane('a','working'),pane('local-target','done')})
host('remote','nuc','r',{pane('remote-target','blocked')})
aliases.nuc='remote'
expect('next_attention','a','remote-target',nil,'s','remote')
-- A failed scan must preserve the remote target's prior acknowledgement.
default='remote'
expect('next_attention','remote-target','local-target',nil,'r','local')
default='local'
failures['remote:program_status:remote-target']='method not found (status=404 code=method_not_found)'
expect('next_attention','a','local-target')
assert(#warnings > 0)
failures['remote:program_status:remote-target']=nil
expect('next_attention','a','local-target')
''')

    def test_cross_host_routing_and_sampled_history(self):
        self.run_lua(r'''
local s = host('local','mac','s',{pane('a','blocked'),pane('b','working')})
host('remote','nuc','r',{pane('c','blocked')})
aliases.nuc='remote'
expect('next_attention','a','c',nil,'s','remote')
assert(selections[1].client_id == 'remote-client' and selections[1].session_id == 'r')
-- The action still originates on Mac while the user's view is on NUC.
default='remote'
expect('next_attention','c',nil,nil,'r')
s.records.a[1].updated_at='new report'
expect('next_attention','c','a',nil,'r','local')
assert(selections[2].client_id == 'client-1' and selections[2].session_id == 's')
assert(inspections[1].host == 'local' and inspections[2].host == 'local')
''')

    def test_app_identity_matching_and_fail_closed(self):
        self.run_lua(r'''
host('local','mac','s',{pane('a','working')})
host('remote','nuc','r',{pane('b','blocked')})
aliases.nuc='remote'
local source = hosts['local'].clients[1]
local match = hosts.remote.clients[1]
local function attempt_failure(fragment)
  local f, p = #focused, #performs
  helper_error=nil
  fails(function() invoke('next_attention','a') end, 'Rex navigation:')
  assert(helper_error and helper_error:find(fragment, 1, true), tostring(helper_error))
  assert(#focused == f and #performs == p)
end
local other = vim.deepcopy(match); other.client_id='other'; other.info.label='other device'
hosts.remote.clients={other, match}
expect('next_attention','a','b',nil,'s','remote')
assert(selections[#selections].client_id == 'remote-client')
local duplicate=vim.deepcopy(match); duplicate.client_id='duplicate'
hosts.remote.clients={match,duplicate}
attempt_failure('ambiguous')
hosts.remote.clients={other}
attempt_failure('not connected')
for _, field in ipairs({'platform','name'}) do
  local mismatch=vim.deepcopy(match); mismatch.info[field]='different'
  hosts.remote.clients={mismatch}; attempt_failure('not connected')
end
for _, state in ipairs({'lost','disconnected','unknown'}) do
  match.connection_state=state; hosts.remote.clients={match}; attempt_failure('not connected')
end
match.connection_state=nil
hosts.remote.clients={match, duplicate}; duplicate.connection_state='lost'
expect('next_attention','a','b',nil,'s','remote')
match.connection_state='connected'
expect('next_attention','a','b',nil,'s','remote')
hosts['local'].clients={}
attempt_failure('origin app identity is unavailable')
hosts['local'].clients={source}
source.connection_state='lost'; attempt_failure('origin app identity is unavailable')
source.connection_state=nil; source.info.kind='terminal'; attempt_failure('origin app identity is unavailable')
source.info.kind='app'
for _, field in ipairs({'label','platform','name'}) do
  local value=source.info[field]; source.info[field]=''
  attempt_failure('origin app identity is unavailable')
  source.info[field]=nil; attempt_failure('origin app identity is unavailable')
  source.info[field]=value
end
''')

    def test_local_exact_client_no_target_and_perform_failures(self):
        self.run_lua(r'''
host('local','mac','s',{pane('a','working'),pane('b','blocked')})
-- Several local clients share a label; the source ID is authoritative.
expect('next_attention','a','b','two')
assert(selections[1].client_id == 'two')
local i, f, p = #inspections, #focused, #performs
expect('next_attention','b',nil,'two')
assert(#inspections == i and #focused == f and #performs == p)
for _, reason in ipairs({'refused', 'timeout', 'transport failure'}) do
  failures['local:client.perform:two']=reason
  local before_f, before_p, before_s = #focused, #performs, #selections
  fails(function() invoke('next_program','a','two') end, 'Rex navigation:')
  assert(#focused == before_f+1 and #performs == before_p+1 and #selections == before_s)
end
failures['local:client.perform:two']=nil
failures['local:session.focus_block:b']='focus failed'
local before_p = #performs
fails(function() invoke('next_program','a','two') end, 'Rex navigation:')
assert(#performs == before_p)
''')

    def test_parent_rejects_unshown_reply(self):
        self.run_lua(r'''
host('local','h','s',{pane('a','working'),pane('b','blocked')})
for _, value in ipairs({false, 'missing'}) do
  response_transform=function(op, r)
    if op == 'focus' then if value == 'missing' then r.shown=nil else r.shown=value end end
    return r
  end
  local count=#performs
  fails(function() invoke('next_attention','a') end, 'Rex navigation:')
  assert(#performs == count+1)
end
''')

    def test_fresh_load_has_no_history(self):
        body = r'''
host('local','h','s',{pane('a','working'),pane('b','blocked')})
expect('next_attention','b',nil)
expect('next_attention','a',nil)
'''
        self.run_lua(body)
        self.run_lua(r'''
host('local','h','s',{pane('a','working'),pane('b','blocked')})
expect('next_attention','a','b')
''')


# Project sessions: a fake Rex whose commands are the action's real Python programs,
# run against a fixture home (P.home, set before each body).
PROJECT_HARNESS = r'''
local P = {sessions={}, creates={}, queued={}, picks={}, inputs={}, execs={}, calls={}, fail={},
  target_host='h-local', local_host='h-local'}
local function run_real(argv, field)
  local r = vim.system(argv, {env={HOME=P.home}, text=true}):wait()
  return {code=r.code, [field]=r.stdout}
end
local function session_exec(argv, opts)
  P.execs[#P.execs+1] = {argv=argv, opts=opts}
  local f = P.fail.exec
  if f == 'transport' then return nil, 'no session' end
  if f == 'timeout' then return {timed_out=true, code=-1, output=''} end
  if f == 'truncated' then return {truncated=true, code=0, output='{'} end
  if f == 'exit' then return {code=1, output='boom'} end
  if f == 'json' then return {code=0, output='not json'} end
  local r = run_real(argv, 'output')
  r.output = 'motd line\r\n' .. r.output:gsub('\n', '\r\n')
  return r
end
rex.exec = setmetatable({session=session_exec}, {__call=function() error('local exec used') end})
local function use_local_exec()
  rex.exec = function(argv, opts)
    if argv[1] == navigation_cli then
      assert(argv[#argv] == 'server.status' and opts.env.REX_SESSION == false)
      return {code=0, stdout=vim.json.encode({host_id=P.local_host})}
    end
    P.execs[#P.execs+1] = {argv=argv, opts=opts, local_exec=true}
    return run_real(argv, 'stdout')
  end
end
rex.call = function(method, args)
  P.calls[#P.calls+1] = method
  if method == 'server.status' then return {host_id=P.target_host} end
  if method == 'session.list' then
    if P.fail.list then return nil, 'list down' end
    local out = {}
    for _, label in ipairs(P.sessions) do out[#out+1] = {session_id='id-'..label, label=label} end
    return {sessions=out}
  end
  if method == 'session.create' then
    P.creates[#P.creates+1] = vim.deepcopy(args)
    if P.fail.create then return nil, 'create down' end
    return {session_id='new-'..#P.creates, initial_windows={{window_id='win-'..#P.creates, block_ids={'b'}}}}
  end
  error('unexpected call ' .. method)
end
rex.client.queue = function(name, args)
  if P.fail.queue then error('queue down') end
  P.queued[#P.queued+1] = {name=name, args=args}
end
rex.ui = {
  pick=function(opts) P.picks[#P.picks+1] = opts; return P.answer_pick(opts) end,
  input=function(opts) P.inputs[#P.inputs+1] = opts; return P.answer_input(opts) end,
}
local function project(choice, typed)
  P.answer_pick = function() if type(choice) == 'table' then return nil, choice[1] end; return choice end
  P.answer_input = function() if type(typed) == 'table' then return nil, typed[1] end; return typed end
  return actions.new_project_session.run({client_id='client-1', session_id='s', block_id='blk'}, {})
end
local function reset()
  P.creates, P.queued, P.picks, P.inputs, P.execs, P.calls, P.fail = {}, {}, {}, {}, {}, {}, {}
end
local function created(label, cwd)
  local c = assert(P.creates[#P.creates])
  assert(c.label == label, vim.inspect(c))
  local block = c.initial_windows[1].layout.block
  assert(block.flavor == 'com.superlogical.terminal.shell' and block.options.cwd == cwd, vim.inspect(c))
end
local function item_ids()
  local ids = {}
  for _, item in ipairs(P.picks[#P.picks].items) do ids[#ids+1] = item.id end
  return ids
end
'''


@unittest.skipUnless(shutil.which('nvim') and shutil.which('chezmoi') and shutil.which('python3'),
                     'chezmoi, Neovim and python3 are required for Rex Lua behavioral tests')
class RexProjectSessions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='rex projects ')
        self.addCleanup(tmp.cleanup)
        self.home = Path(os.path.realpath(tmp.name)) / 'home'
        self.projects = self.home / 'Projects'

    def git(self, *args, cwd):
        subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True,
                       env={**os.environ, 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'})

    def fixture(self):
        alpha = self.projects / 'alpha'
        (alpha / 'sub' / 'deeper').mkdir(parents=True)
        self.git('init', '-q', cwd=alpha)
        self.git('-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '--allow-empty', '-m', 'init',
                 cwd=alpha)
        self.git('worktree', 'add', '-q', '-b', 'feat', str(alpha / '.worktrees' / 'feat'), cwd=alpha)
        for name in ('beta space', 'émoji-ü', 'x;$(touch pwned)', '.hidden', 'Zeta', 'bad\x01name', ' lead',
                     'a' * 129):
            (self.projects / name).mkdir()
        (self.projects / 'file.txt').write_text('')

    def run_project(self, body):
        prefix = 'P.home = ' + json.dumps(str(self.home), ensure_ascii=False) + '\n'
        RexNavigation.run_lua(self, PROJECT_HARNESS + prefix + body)

    def test_project_session_creation(self):
        self.fixture()
        self.run_project(r'''
assert(bindings['ctrl+b>c'] == 'new_project_session')
local a = actions.new_project_session
assert(a.title == 'New Project Session' and a.category == 'Sessions')
local result = project(P.home .. '/Projects/alpha')
created('alpha', P.home .. '/Projects/alpha')
assert(#P.creates == 1 and result.label == 'alpha' and result.session_id == 'new-1')
assert(P.picks[1].title == 'New Project Session')
local proj = P.home .. '/Projects/'
local want = {proj..' lead', proj..string.rep('a', 129), proj..'alpha', proj..'bad\1name', proj..'beta space',
  proj..'x;$(touch pwned)', proj..'Zeta', proj..'émoji-ü', 'other'}
assert(vim.deep_equal(item_ids(), want), vim.inspect(item_ids()))
local last = P.picks[1].items[#P.picks[1].items]
assert(last.title == 'Other directory…' and P.picks[1].items[3].title == 'alpha')
assert(P.picks[1].items[3].subtitle == proj..'alpha')
assert(vim.deep_equal(P.queued, {{name='session.select', args={session_id='new-1', window_id='win-1'}}}))
assert(P.execs[1].opts.block == 'blk' and P.execs[1].argv[1] == 'python3')
reset()
project('other', '~/Projects/alpha/sub/deeper')
assert(P.inputs[1].title == 'Project directory' and P.inputs[1].value == P.home .. '/')
created('alpha', P.home .. '/Projects/alpha/sub/deeper')
assert(#P.creates == 1 and #P.queued == 1)
''')
        self.assertFalse((self.projects / 'pwned').exists())

    def test_project_session_paths(self):
        self.run_project(r'''
project({'cancelled'})
assert(vim.deep_equal(item_ids(), {'other'}), vim.inspect(item_ids()))
assert(#P.creates == 0)
''')
        self.fixture()
        self.run_project(r'''
local proj = P.home .. '/Projects/'
for _, case in ipairs({
  {proj..'beta space', 'beta space'}, {proj..'émoji-ü', 'émoji-ü'},
  {proj..'x;$(touch pwned)', 'x;$(touch pwned)'}, {proj..'Zeta', 'Zeta'},
  {proj..'alpha/.worktrees/feat', 'feat'}, {proj..'alpha/.worktrees/feat/', 'feat'},
}) do
  reset()
  project('other', case[1])
  created(case[2], (case[1]:gsub('/$', '')))
end
for _, case in ipairs({
  {proj..'missing', 'not an accessible directory'}, {proj..'file.txt', 'not an accessible directory'},
  {'Projects/alpha', 'absolute path'}, {proj..'bad\1name', 'control character'},
  {proj..' lead', 'starts or ends with a space'}, {proj..string.rep('a', 129), 'longer than 128'},
}) do
  reset()
  fails(function() project('other', case[1]) end, case[2])
  assert(#P.creates == 0 and #P.queued == 0)
end
''')
        self.assertFalse((self.projects / 'pwned').exists())

    def test_project_session_collisions(self):
        self.fixture()
        self.run_project(r'''
P.sessions = {'alpha', 'alpha (2)', 'beta space'}
project(P.home .. '/Projects/alpha')
created('alpha (3)', P.home .. '/Projects/alpha')
assert(vim.deep_equal(P.calls, {'session.list', 'session.create'}), vim.inspect(P.calls))
reset()
P.sessions = {'alpha'}
project(P.home .. '/Projects/alpha')
created('alpha (2)', P.home .. '/Projects/alpha')
reset()
P.sessions = {'Alpha'}
project(P.home .. '/Projects/alpha')
created('alpha', P.home .. '/Projects/alpha')
''')

    def test_project_session_failures(self):
        self.fixture()
        self.run_project(r'''
local alpha = P.home .. '/Projects/alpha'
for _, answer in ipairs({{'cancelled'}, {'timeout'}}) do
  reset()
  assert(project(answer) == nil)
  assert(#P.execs == 1 and #P.creates == 0 and #P.queued == 0)
  reset()
  assert(project('other', answer) == nil)
  assert(#P.execs == 1 and #P.creates == 0)
end
reset()
fails(function() project({'failed'}) end, 'no answer from the palette (failed)')
reset()
fails(function() actions.new_project_session.run({session_id='s'}, {}) end, 'needs an attached Rex app')
assert(#P.execs == 0)
for _, f in ipairs({{'transport', 'did not run'}, {'timeout', 'timed out'}, {'truncated', 'truncated'},
                    {'exit', 'exit 1'}, {'json', 'invalid reply'}}) do
  reset(); P.fail.exec = f[1]
  fails(function() project(alpha) end, f[2])
  assert(#P.picks == 0 and #P.creates == 0)
end
reset(); P.fail.list = true
fails(function() project(alpha) end, 'listing sessions failed')
assert(#P.creates == 0)
reset(); P.fail.create = true
fails(function() project(alpha) end, 'creating alpha failed')
assert(#P.creates == 1 and #P.queued == 0)
reset(); P.fail.queue = true
fails(function() project(alpha) end, 'Created alpha; select it with Ctrl+B then W')
assert(#P.creates == 1)
''')

    def test_project_session_local_fallback(self):
        self.fixture()
        self.run_project(r'''
use_local_exec()
project(P.home .. '/Projects/alpha')
created('alpha', P.home .. '/Projects/alpha')
assert(P.execs[1].local_exec)
reset()
P.target_host = 'h-nuc'
fails(function() project(P.home .. '/Projects/alpha') end, "cannot run commands on the session's host")
assert(#P.execs == 0 and #P.picks == 0 and #P.creates == 0)
''')


if __name__ == '__main__':
    unittest.main()
