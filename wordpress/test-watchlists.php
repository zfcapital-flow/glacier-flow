<?php
// 模擬兩位會員與競爭寫入，檢查帳號邊界和版本保護。
$options = array(); $uid = 0; $race = false;
function get_current_user_id() { global $uid; return $uid; }
function is_user_logged_in() { return get_current_user_id() > 0; }
function wp_salt($s) { return 'test-only-salt'; }
function wp_json_encode($x, $flags = 0) { return json_encode($x, $flags); }
function get_option($k, $default = false) { global $options; return $options[$k] ?? $default; }
function add_option($k, $v, $x = '', $autoload = false) { global $options; if (isset($options[$k])) return false; $options[$k] = $v; return true; }
function wp_cache_delete($k, $group) {}
function add_action($event, $fn, $priority = 10) {}
class WP_Error { public function __construct(public $code, public $message, public $data) {} }
class WP_REST_Response {
    public $headers = array();
    public function __construct(public $data, public $status = 200) {}
    public function header($k, $v) { $this->headers[$k] = $v; }
}
class DB {
    public $options = 'test_options';
    public function prepare($q, ...$args) { return $args; }
    public function query($args) {
        global $options, $race;
        list($new, $key, $old) = $args;
        if ($race) { $options[$key] = str_replace('"revision":1', '"revision":2', $old); $race = false; }
        if (($options[$key] ?? null) !== $old) return 0;
        $options[$key] = $new; return 1;
    }
}
$wpdb = new DB();
class Request { public function __construct(public $data) {} public function get_json_params() { return $this->data; } }
function check($yes, $label) { if (!$yes) throw new Exception($label); echo "通過：$label\n"; }
require __DIR__ . '/member-watchlists.php';
check(zff_watchlist_permission() instanceof WP_Error, '匿名拒絕');
$uid = 11;
check(zff_watchlist_permission() === true, '一般登入會員可使用，不需要指定名單');
$req = array('revision' => 0, 'request' => 'request-0001', 'prefs' => array('glacier_fav_lists' => '{"cur":0,"lists":[{"n":"測試","ids":["2330"]}]}'));
$r = zff_watchlist_save(new Request($req));
check($r->status === 200 && $r->data['revision'] === 1, '首次儲存');
check($r->headers['Cache-Control'] === 'private, no-store, max-age=0', '回應禁止快取');
check(!isset($r->data['request']) && strlen($r->data['owner']) === 64, '身分不包含帳號或電子信箱');
check(zff_watchlist_save(new Request($req))->data['revision'] === 1, '失去確認後重試不重複寫入');
$req['request'] = 'request-0002';
check(zff_watchlist_save(new Request($req))->status === 409, '舊裝置版本不可蓋過新版本');
$req['revision'] = 1; $race = true;
check(zff_watchlist_save(new Request($req))->status === 409, '同時寫入使用原子比較保護');
$uid = 22;
check(zff_watchlist_read()['revision'] === 0, '另一個帳號讀不到第一位會員清單');
$req['revision'] = 0; $req['user_id'] = 11;
$r = zff_watchlist_save(new Request($req));
check($r->status === 200 && isset($options['zff_watchlists_22']), '偽造會員編號無法寫入別人帳號');
$req['prefs'] = array('private_secret' => '"x"');
check(zff_watchlist_save(new Request($req)) instanceof WP_Error, '拒絕清單以外的資料鍵');
$uid = 11;
check(zff_watchlist_read()['revision'] === 2, '另一會員的寫入不改動原會員資料');
check(is_object(zff_watchlist_response(array('prefs' => array(), 'revision' => 0))->data['prefs']), '空清單仍回傳物件，後續可新增設定');
$uid = 33;
$r = zff_watchlist_save(new Request(array('revision' => 0, 'request' => 'request-0101', 'prefs' => array('glacier_lines' => '{"2330":[]}', 'glacier_zp2_mine' => '{"cur":0,"lists":[]}', 'glacier_kmode' => 'W'))));
check($r->status === 200, '畫線、我的條件、顯示設定（非 JSON 字串）都能存');
$r = zff_watchlist_save(new Request(array('revision' => 1, 'request' => 'request-0102', 'prefs' => array('glacier_rt_hist' => '[]'))));
check($r instanceof WP_Error, '盤中提醒紀錄不收');
$r = zff_watchlist_save(new Request(array('revision' => 1, 'request' => 'request-0103', 'prefs' => array('glacier_lines' => str_repeat('x', 300001)))));
check($r instanceof WP_Error, '單一設定過大拒收');
