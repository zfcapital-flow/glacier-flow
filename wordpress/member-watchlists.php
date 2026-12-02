<?php
// 官網個人設定（自選清單、畫線、指標篩選的我的條件、顯示設定）：資料只存在官網資料庫，身分取自登入工作階段。
// 2026-12-02 使用者：除了自選清單，其他設定也都跟著官網帳號。
function zff_watchlist_key() { return 'zff_watchlists_' . get_current_user_id(); }
function zff_watchlist_read() {
    $raw = get_option(zff_watchlist_key(), '');
    $doc = $raw ? json_decode($raw, true) : null;
    return $doc ?: array('revision' => 0, 'prefs' => new stdClass(), 'request' => '');
}
function zff_watchlist_response($doc, $status = 200) {
    $doc['prefs'] = (object)$doc['prefs'];
    $doc['owner'] = hash_hmac('sha256', (string)get_current_user_id(), wp_salt('auth'));
    unset($doc['request']);
    $r = new WP_REST_Response($doc, $status);
    $r->header('Cache-Control', 'private, no-store, max-age=0');
    $r->header('Vary', 'Cookie');
    return $r;
}
function zff_watchlist_permission() {
    return is_user_logged_in() ?: new WP_Error('login_required', '請先登入官網。', array('status' => 401));
}
function zff_watchlist_save($req) {
    global $wpdb;
    $p = $req->get_json_params();
    if (!is_array($p) || !isset($p['revision'], $p['request'], $p['prefs']) ||
        !is_int($p['revision']) || !is_string($p['request']) ||
        !preg_match('/^[a-zA-Z0-9-]{8,80}$/D', $p['request']) || !is_array($p['prefs']) || count($p['prefs']) > 300) {
        return new WP_Error('invalid_payload', '清單格式不正確。', array('status' => 400));
    }
    foreach ($p['prefs'] as $k => $v) {
        if (!preg_match('/^glacier_[0-9A-Za-z_.:-]{1,80}$/D', $k) || preg_match('/^glacier_(picks|rt_|custom_groups|sync_|kd_)/', $k) || !is_string($v) || strlen($v) > 300000) {
            return new WP_Error('invalid_pref', '清單格式不正確。', array('status' => 400));
        }
    }
    $encoded = wp_json_encode($p['prefs']);
    if (strlen($encoded) > 1500000) return new WP_Error('too_large', '設定內容過多。', array('status' => 413));
    $old = get_option(zff_watchlist_key(), '');
    $current = $old ? json_decode($old, true) : array('revision' => 0, 'prefs' => new stdClass(), 'request' => '');
    if ($current['request'] === $p['request']) return zff_watchlist_response($current);
    if ($current['revision'] !== $p['revision']) return zff_watchlist_response($current, 409);
    $next = array('revision' => $current['revision'] + 1, 'prefs' => (object)$p['prefs'], 'request' => $p['request']);
    $key = zff_watchlist_key();
    $value = wp_json_encode($next);
    if (!$current['revision']) {
        $saved = add_option($key, $value, '', false);
    } else {
        $saved = $wpdb->query($wpdb->prepare("UPDATE {$wpdb->options} SET option_value = %s WHERE option_name = %s AND option_value = %s", $value, $key, $old));
        wp_cache_delete($key, 'options');
    }
    if (!$saved) {
        wp_cache_delete($key, 'options');
        return zff_watchlist_response(zff_watchlist_read(), 409);
    }
    return zff_watchlist_response($next);
}
add_action('rest_api_init', function() {
    register_rest_route('zf-flow/v1', '/watchlists', array(
        array('methods' => 'GET', 'callback' => function() { return zff_watchlist_response(zff_watchlist_read()); }, 'permission_callback' => 'zff_watchlist_permission'),
        array('methods' => 'POST', 'callback' => 'zff_watchlist_save', 'permission_callback' => 'zff_watchlist_permission')
    ));
});
add_action('wp_footer', function() {
    if (!is_user_logged_in()) return;
    $config = array('url' => rest_url('zf-flow/v1/watchlists'), 'nonce' => wp_create_nonce('wp_rest'));
    echo '<script>window.ZFF_WATCHLIST_CONFIG=' . wp_json_encode($config, JSON_HEX_TAG | JSON_HEX_AMP) . ';</script>';
    echo '<script>';
    ?>
__BRIDGE_JS__
    <?php
    echo '</script>';
}, 99);
