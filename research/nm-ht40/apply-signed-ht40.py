#!/usr/bin/env python3
"""Signed HT40 direction for aligned 5 GHz AP pairs; retain other-band policy."""
import difflib
import sys
from pathlib import Path

root=Path.cwd()
config=root/"src/core/supplicant/nm-supplicant-config.c"
verify=root/"src/core/supplicant/nm-supplicant-settings-verify.c"
tests=root/"src/core/supplicant/tests/test-supplicant-config.c"

def replace_once(s,old,new):
    if s.count(old)!=1:
        raise RuntimeError("unexpected source anchor: "+old[:160])
    return s.replace(old,new)

old=config.read_text()
s=old
# Preserve the earlier AKM quirk (this helper runs AFTER it in %prep).
if "quirk_is_brcmfmac" not in s:
    raise RuntimeError("previous experimental WPA quirk missing")
s=replace_once(s,"static void\nget_ap_params(", """/* Standard aligned 5 GHz 40 MHz pairs.  Keep the existing policy
 * for other bands and unrecognised frequencies. Regulatory/capability
 * validation remains with the supplicant and kernel. */
static int
ap_ht40_direction(guint freq)
{
    static const guint first_channels[] = {36, 52, 100, 116, 132, 149, 165};
    guint channel;
    guint i;

    if (freq < 5000 || freq >= 5900 || (freq - 5000) % 5 != 0)
        return 1;
    channel = (freq - 5000) / 5;
    for (i = 0; i < G_N_ELEMENTS(first_channels); i++) {
        guint first = first_channels[i];

        if (channel == first || channel == first + 8)
            return 1;
        if (channel == first + 4 || channel == first + 12)
            return -1;
    }
    return 1;
}

static void
get_ap_params(""")
s=replace_once(s,"guint                        *out_ht40,","int                          *out_ht40,")
s=replace_once(s,"case NM_SETTING_WIRELESS_CHANNEL_WIDTH_40MHZ:\n        *out_ht40             = 1;",
               "case NM_SETTING_WIRELESS_CHANNEL_WIDTH_40MHZ:\n        *out_ht40             = ap_ht40_direction(freq);")
s=replace_once(s,"if (center_channel) {\n                *out_ht40             = 1;",
               "if (center_channel) {\n                *out_ht40             = ap_ht40_direction(freq);")
s=replace_once(s,"guint         ht40;","int           ht40;")
s=replace_once(s,'if (!nm_supplicant_config_add_option(self, "ht40", ht40 ? "1" : "0", -1, NULL, error))',
               'if (!nm_supplicant_config_add_option(self, "ht40", ht40 < 0 ? "-1" : ht40 ? "1" : "0", -1, NULL, error))')

vold=verify.read_text()
v=replace_once(vold,"const guint32        int_low;","const gint32         int_low;")
# Both bounds signed so the existing low < high assertion and comparisons
# cannot promote a negative low bound to unsigned. Existing maxima fit int32.
v=replace_once(v,"const guint32        int_high;","const gint32         int_high;")
v=replace_once(v,'OPT_INT("ht40", 0, 1),','OPT_INT("ht40", -1, 1),')

told=tests.read_text()
t=replace_once(told,"NMTST_DEFINE();", """static void
test_ap_signed_ht40(void)
{
    static const guint first_channels[] = {36, 52, 100, 116, 132, 149, 165};
    static const NMSettingWirelessChannelWidth widths[] = {
        NM_SETTING_WIRELESS_CHANNEL_WIDTH_AUTO,
        NM_SETTING_WIRELESS_CHANNEL_WIDTH_20MHZ,
        NM_SETTING_WIRELESS_CHANNEL_WIDTH_40MHZ,
        NM_SETTING_WIRELESS_CHANNEL_WIDTH_80MHZ,
    };
    gpointer logging = nmtst_logging_disable(TRUE);
    guint b, p, w;

    g_assert_cmpint(nm_supplicant_settings_verify_setting("ht40", "-1", 2),
                    ==, NM_SUPPL_OPT_TYPE_INT);
    g_assert_cmpint(nm_supplicant_settings_verify_setting("ht40", "0", 1),
                    ==, NM_SUPPL_OPT_TYPE_INT);
    g_assert_cmpint(nm_supplicant_settings_verify_setting("ht40", "1", 1),
                    ==, NM_SUPPL_OPT_TYPE_INT);
    g_assert_cmpint(nm_supplicant_settings_verify_setting("ht40", "-2", 2),
                    ==, NM_SUPPL_OPT_TYPE_INVALID);
    g_assert_cmpint(nm_supplicant_settings_verify_setting("ht40", "2", 1),
                    ==, NM_SUPPL_OPT_TYPE_INVALID);
    g_assert_cmpint(nm_supplicant_settings_verify_setting("scan_ssid", "-1", 2),
                    ==, NM_SUPPL_OPT_TYPE_INVALID);

    /* All four primaries in each existing 80 MHz block, all widths.
     * Include 2.4 GHz channel 1 and 6 GHz channel 1 as unchanged controls. */
    for (b = 0; b < G_N_ELEMENTS(first_channels) + 2; b++) {
        for (p = 0; p < (b < G_N_ELEMENTS(first_channels) ? 4u : 1u); p++) {
            for (w = 0; w < G_N_ELEMENTS(widths); w++) {
                gs_unref_object NMSupplicantConfig *config = NULL;
                gs_unref_object NMSettingWireless *wifi = NULL;
                gs_unref_variant GVariant *dict = NULL;
                gs_unref_bytes GBytes *ssid = g_bytes_new_static("ht40-test", 9);
                gs_free_error GError *error = NULL;
                gint32 direction, center, maxwidth;
                gboolean wide = w >= 2;
                gboolean is5 = b < G_N_ELEMENTS(first_channels);
                guint freq = is5 ? 5000 + 5 * (first_channels[b] + 4 * p)
                                : b == G_N_ELEMENTS(first_channels) ? 2412 : 5955;
                int expected = !wide ? 0 : is5 && (p % 2) ? -1 : 1;

                if (!is5 && freq == 2412 && w == 3)
                    continue; /* 80 MHz is not a valid 2.4 GHz setting. */
                config = nm_supplicant_config_new(NM_SUPPL_CAP_MASK_T_AP_YES, NULL);
                wifi = NM_SETTING_WIRELESS(nm_setting_wireless_new());
                g_object_set(wifi, NM_SETTING_WIRELESS_SSID, ssid,
                             NM_SETTING_WIRELESS_MODE, NM_SETTING_WIRELESS_MODE_AP,
                             NM_SETTING_WIRELESS_CHANNEL_WIDTH, widths[w], NULL);
                g_assert(nm_supplicant_config_add_setting_wireless(config, wifi, freq, &error));
                g_assert_no_error(error);
                dict = nm_supplicant_config_to_variant(config);
                g_assert(g_variant_lookup(dict, "ht40", "i", &direction));
                g_assert_cmpint(direction, ==, expected);
                if (w == 3) {
                    g_assert(g_variant_lookup(dict, "vht_center_freq1", "i", &center));
                    g_assert_cmpint(center, ==, is5 ? 5000 + 5 * (first_channels[b] + 6) : 5985);
                    g_assert(g_variant_lookup(dict, "max_oper_chwidth", "i", &maxwidth));
                    g_assert_cmpint(maxwidth, ==, 1);
                } else {
                    g_assert(!g_variant_lookup(dict, "vht_center_freq1", "i", &center));
                    if (w == 2) {
                        g_assert(g_variant_lookup(dict, "max_oper_chwidth", "i", &maxwidth));
                        g_assert_cmpint(maxwidth, ==, 0);
                    } else
                        g_assert(!g_variant_lookup(dict, "max_oper_chwidth", "i", &maxwidth));
                }
            }
        }
    }
    /* STA with a fixed frequency must not acquire an AP-only HT40 option. */
    {
        gs_unref_object NMSupplicantConfig *config =
            nm_supplicant_config_new(NM_SUPPL_CAP_MASK_NONE, NULL);
        gs_unref_object NMSettingWireless *wifi =
            NM_SETTING_WIRELESS(nm_setting_wireless_new());
        gs_unref_bytes GBytes *ssid = g_bytes_new_static("ht40-test", 9);
        gs_unref_variant GVariant *dict = NULL;
        gs_free_error GError *error = NULL;
        gint32 direction;

        g_object_set(wifi, NM_SETTING_WIRELESS_SSID, ssid,
                     NM_SETTING_WIRELESS_MODE, NM_SETTING_WIRELESS_MODE_INFRA, NULL);
        g_assert(nm_supplicant_config_add_setting_wireless(config, wifi, 5200, &error));
        g_assert_no_error(error);
        dict = nm_supplicant_config_to_variant(config);
        g_assert(!g_variant_lookup(dict, "ht40", "i", &direction));
    }
    nmtst_logging_reenable(logging);
}

NMTST_DEFINE();""")
t=replace_once(t,'    g_test_add_func("/supplicant-config/wifi-open", test_wifi_open);',
               '    g_test_add_func("/supplicant-config/ap-signed-ht40", test_ap_signed_ht40);\n    g_test_add_func("/supplicant-config/wifi-open", test_wifi_open);')
changes=[(config,old,s),(verify,vold,v),(tests,told,t)]
patch=[]
for p,before,after in changes:
    rel=p.relative_to(root).as_posix()
    patch.extend(difflib.unified_diff(before.splitlines(True),after.splitlines(True),"a/"+rel,"b/"+rel))
Path(sys.argv[1]).write_text("".join(patch))
for p,_,after in changes:
    p.write_text(after)
print("".join(patch))
