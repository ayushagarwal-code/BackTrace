"""Idempotently patch a Capacitor 6 Android project for BackTrace.

Patches:
1. app/src/main/AndroidManifest.xml:
   - Enables android:usesCleartextTraffic="true" for local LAN/Tailscale HTTP PC pairing.
   - Sets android:exported="true" and android:launchMode="singleTask" on MainActivity.
   - Adds ACTION_SEND intent filters for image/*, text/plain, application/pdf, and */*.
2. app/src/main/java/<pkg>/BackTraceSharePlugin.java & MainActivity.java:
   - Pure Java 17 Capacitor plugin + Activity share-sheet capture (no Kotlin).
   - Reads EXTRA_SUBJECT / EXTRA_TEXT / EXTRA_STREAM safely with byte/char caps.
   - Uses separate catch blocks (never multi-catch related exception subclasses).
3. app/build.gradle:
   - Sets monotonic versionCode and versionName.
   - Configures env-var-driven PKCS12 release signing (zero hardcoded secrets).
"""

from __future__ import annotations

import argparse
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ANDROID_NS = "http://schemas.android.com/apk/res/android"
ET.register_namespace("android", ANDROID_NS)

SHARE_MIME_TYPES = ("image/*", "text/plain", "application/pdf", "*/*")

SHARE_PLUGIN_TEMPLATE = """package __PACKAGE__;

import android.app.Activity;
import android.content.ContentResolver;
import android.content.Context;
import android.content.Intent;
import android.database.Cursor;
import android.net.Uri;
import android.os.Build;
import android.provider.OpenableColumns;
import android.util.Base64;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.util.Iterator;
import java.util.UUID;
import org.json.JSONException;
import org.json.JSONObject;

@CapacitorPlugin(name = "BackTraceShare")
public class BackTraceSharePlugin extends Plugin {
    private static final int MAX_SHARE_TEXT_CHARS = 65536;
    private static final int MAX_STREAM_BYTES = 4 * 1024 * 1024;
    private static JSONObject pendingPayload = null;
    private static BackTraceSharePlugin activeInstance = null;

    @Override
    public void load() {
        super.load();
        activeInstance = this;
        JSONObject snapshot = getPendingSnapshot();
        if (snapshot != null) {
            emitShare(snapshot);
        }
    }

    @Override
    protected void handleOnDestroy() {
        if (activeInstance == this) {
            activeInstance = null;
        }
        super.handleOnDestroy();
    }

    private static synchronized void setPending(JSONObject payload) {
        pendingPayload = payload;
    }

    private static synchronized JSONObject getPendingSnapshot() {
        return pendingPayload;
    }

    private static synchronized void clearPending() {
        pendingPayload = null;
    }

    public static void deliverShare(JSONObject payload) {
        if (payload == null) {
            return;
        }
        setPending(payload);
        BackTraceSharePlugin instance = activeInstance;
        if (instance != null) {
            instance.emitShare(payload);
        }
    }

    private void emitShare(JSONObject payload) {
        JSObject js = toJsObject(payload);
        js.put("hasShare", true);
        notifyListeners("shareReceived", js, true);
    }

    private static JSObject toJsObject(JSONObject src) {
        JSObject dst = new JSObject();
        if (src == null) {
            return dst;
        }
        Iterator<String> keys = src.keys();
        while (keys.hasNext()) {
            String key = keys.next();
            try {
                dst.put(key, src.get(key));
            } catch (JSONException ignored) {
                // Skip unreadable fields safely.
            }
        }
        return dst;
    }

    @PluginMethod
    public void getPendingShare(PluginCall call) {
        JSONObject snapshot = getPendingSnapshot();
        if (snapshot == null) {
            JSObject empty = new JSObject();
            empty.put("hasShare", false);
            call.resolve(empty);
            return;
        }
        JSObject res = toJsObject(snapshot);
        res.put("hasShare", true);
        call.resolve(res);
    }

    @PluginMethod
    public void clearPendingShare(PluginCall call) {
        clearPending();
        JSObject res = new JSObject();
        res.put("ok", true);
        call.resolve(res);
    }

    @PluginMethod
    public void openOfficialUpdates(PluginCall call) {
        Activity activity = getActivity();
        if (activity == null) {
            call.reject("Activity unavailable.");
            return;
        }
        try {
            // Fixed, public release URL; no network access or arbitrary URL from the app.
            activity.startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse("https://github.com/ayushagarwal-code/BackTrace/releases/latest")));
            call.resolve();
        } catch (RuntimeException ex) {
            call.reject("No browser available. Visit the official release URL from a browser.");
        }
    }

    @PluginMethod
    public void shareText(PluginCall call) {
        String text = call.getString("text", "");
        String title = call.getString("title", "Share from BackTrace");
        if (text == null || text.isEmpty()) {
            call.reject("Nothing to share.");
            return;
        }
        Activity activity = getActivity();
        if (activity == null) {
            call.reject("Activity unavailable.");
            return;
        }
        Intent sendIntent = new Intent(Intent.ACTION_SEND);
        sendIntent.setType("text/plain");
        sendIntent.putExtra(Intent.EXTRA_TEXT, text);
        Intent chooser = Intent.createChooser(sendIntent, title);
        try {
            activity.startActivity(chooser);
            JSObject ok = new JSObject();
            ok.put("ok", true);
            call.resolve(ok);
        } catch (RuntimeException ex) {
            call.reject("Could not open share sheet: " + ex.getMessage());
        }
    }

    private static String clampText(CharSequence raw) {
        if (raw == null) {
            return "";
        }
        String value = raw.toString();
        if (value.length() > MAX_SHARE_TEXT_CHARS) {
            return value.substring(0, MAX_SHARE_TEXT_CHARS);
        }
        return value;
    }

    private static String resolveDisplayName(ContentResolver resolver, Uri uri) {
        if (uri == null || resolver == null) {
            return "shared-screenshot";
        }
        Cursor cursor = null;
        try {
            cursor = resolver.query(
                uri,
                new String[] { OpenableColumns.DISPLAY_NAME },
                null,
                null,
                null
            );
            if (cursor != null && cursor.moveToFirst()) {
                int idx = cursor.getColumnIndex(OpenableColumns.DISPLAY_NAME);
                if (idx >= 0) {
                    String name = cursor.getString(idx);
                    if (name != null && !name.isEmpty()) {
                        return name.replace("\\\\", "_").replace("/", "_");
                    }
                }
            }
        } catch (RuntimeException ignored) {
            // Fall back to URI segment safely.
        } finally {
            if (cursor != null) {
                cursor.close();
            }
        }
        String last = uri.getLastPathSegment();
        if (last == null || last.isEmpty()) {
            return "shared-screenshot";
        }
        return last.replace("\\\\", "_").replace("/", "_");
    }

    private static Uri readStreamUri(Intent intent) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            return intent.getParcelableExtra(Intent.EXTRA_STREAM, Uri.class);
        }
        return getLegacyStreamUri(intent);
    }

    @SuppressWarnings("deprecation")
    private static Uri getLegacyStreamUri(Intent intent) {
        return intent.getParcelableExtra(Intent.EXTRA_STREAM);
    }

    public static JSONObject extractSharePayload(Context context, Intent intent) {
        if (intent == null) {
            return null;
        }
        String action = intent.getAction();
        String type = intent.getType();
        if (!Intent.ACTION_SEND.equals(action) || type == null) {
            return null;
        }

        JSONObject payload = new JSONObject();
        try {
            payload.put("id", UUID.randomUUID().toString());
            payload.put("mimeType", clampText(type));
            payload.put("subject", clampText(intent.getStringExtra(Intent.EXTRA_SUBJECT)));
            payload.put("text", clampText(intent.getCharSequenceExtra(Intent.EXTRA_TEXT)));

            Uri streamUri = readStreamUri(intent);
            if (streamUri != null && context != null) {
                ContentResolver resolver = context.getContentResolver();
                String resolvedMime = resolver.getType(streamUri);
                if (resolvedMime != null && !resolvedMime.isEmpty()) {
                    payload.put("mimeType", clampText(resolvedMime));
                }
                payload.put("hasStream", true);
                payload.put("fileName", resolveDisplayName(resolver, streamUri));
                readStreamIntoPayload(resolver, streamUri, payload);
            } else {
                payload.put("hasStream", false);
            }
        } catch (JSONException ignored) {
            return null;
        }
        return payload;
    }

    private static void readStreamIntoPayload(ContentResolver resolver, Uri uri, JSONObject payload) {
        InputStream in = null;
        try {
            in = resolver.openInputStream(uri);
            if (in == null) {
                return;
            }
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buf = new byte[8192];
            int total = 0;
            boolean truncated = false;
            int read;
            while ((read = in.read(buf)) != -1) {
                int remaining = MAX_STREAM_BYTES - total;
                if (remaining <= 0) {
                    truncated = true;
                    break;
                }
                int toWrite = Math.min(read, remaining);
                out.write(buf, 0, toWrite);
                total += toWrite;
                if (toWrite < read) {
                    truncated = true;
                    break;
                }
            }
            if (total > 0) {
                byte[] bytes = out.toByteArray();
                payload.put("base64Data", Base64.encodeToString(bytes, Base64.NO_WRAP));
                payload.put("sizeBytes", total);
                payload.put("truncated", truncated);
            }
        } catch (IOException ignored) {
            // Stream unreadable; metadata still forwarded.
        } catch (SecurityException ignored) {
            // URI permission denied; metadata still forwarded.
        } catch (JSONException ignored) {
            // JSON payload write issue ignored safely.
        } finally {
            if (in != null) {
                try {
                    in.close();
                } catch (IOException ignored) {
                    // Safe close.
                }
            }
        }
    }
}
"""

MAIN_ACTIVITY_TEMPLATE = """package __PACKAGE__;

import android.content.Intent;
import android.os.Bundle;
import android.webkit.WebView;
import com.getcapacitor.BridgeActivity;
import org.json.JSONObject;

public class MainActivity extends BridgeActivity {
    private String pendingShareJs = null;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        registerPlugin(BackTraceSharePlugin.class);
        super.onCreate(savedInstanceState);
        handleShareIntent(getIntent());
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleShareIntent(intent);
    }

    @Override
    public void onResume() {
        super.onResume();
        flushPendingShare();
    }

    private void handleShareIntent(Intent intent) {
        JSONObject payload = BackTraceSharePlugin.extractSharePayload(this, intent);
        if (payload == null) {
            return;
        }
        BackTraceSharePlugin.deliverShare(payload);

        String quotedJson = JSONObject.quote(payload.toString())
            .replace(String.valueOf((char) 0x2028), "\\\\u2028")
            .replace(String.valueOf((char) 0x2029), "\\\\u2029");
        pendingShareJs =
            "(function(){try{"
            + "var p=JSON.parse(" + quotedJson + ");"
            + "window.__backtracePendingShare=p;"
            + "window.dispatchEvent(new CustomEvent('backtrace-share',{detail:p}));"
            + "}catch(e){}})();";

        // Prevent duplicate dispatch after configuration changes.
        intent.setAction(Intent.ACTION_MAIN);
        flushPendingShare();
    }

    private void flushPendingShare() {
        if (pendingShareJs == null || this.bridge == null) {
            return;
        }
        final WebView webView = this.bridge.getWebView();
        if (webView == null) {
            return;
        }
        final String jsToRun = pendingShareJs;
        webView.post(new Runnable() {
            @Override
            public void run() {
                webView.evaluateJavascript(jsToRun, null);
            }
        });
        webView.postDelayed(new Runnable() {
            @Override
            public void run() {
                if (pendingShareJs != null && jsToRun.equals(pendingShareJs)) {
                    webView.evaluateJavascript(jsToRun, null);
                    pendingShareJs = null;
                }
            }
        }, 700);
    }
}
"""

SIGNING_CONFIG_BLOCK = """
    signingConfigs {
        release {
            def ksPath = System.getenv("ANDROID_KEYSTORE_PATH")
            if (ksPath != null && !ksPath.isEmpty()) {
                storeFile file(ksPath)
                storeType "PKCS12"
                storePassword System.getenv("ANDROID_KEYSTORE_PASSWORD")
                keyAlias System.getenv("ANDROID_KEY_ALIAS")
                keyPassword System.getenv("ANDROID_KEY_PASSWORD")
            }
        }
    }
"""

RELEASE_SIGNING_LINE = """            def ksPath = System.getenv("ANDROID_KEYSTORE_PATH")
            if (ksPath != null && !ksPath.isEmpty()) {
                signingConfig signingConfigs.release
            }"""


def _attr(name: str) -> str:
    return f"{{{ANDROID_NS}}}{name}"


def patch_manifest(manifest_path: Path) -> None:
    if not manifest_path.is_file():
        raise FileNotFoundError(f"AndroidManifest.xml not found: {manifest_path}")

    tree = ET.parse(manifest_path)
    root = tree.getroot()
    app_el = root.find("application")
    if app_el is None:
        raise ValueError("Missing <application> element in AndroidManifest.xml")

    app_el.set(_attr("usesCleartextTraffic"), "true")

    target_activity = None
    for act in app_el.findall("activity"):
        name = act.get(_attr("name"), "")
        if name == ".MainActivity" or name.endswith(".MainActivity"):
            target_activity = act
            break
    if target_activity is None:
        activities = app_el.findall("activity")
        if not activities:
            raise ValueError("No <activity> found in AndroidManifest.xml")
        target_activity = activities[0]

    target_activity.set(_attr("exported"), "true")
    target_activity.set(_attr("launchMode"), "singleTask")

    existing_send_mimes: set[str] = set()
    for flt in target_activity.findall("intent-filter"):
        has_send = any(
            a.get(_attr("name")) == "android.intent.action.SEND"
            for a in flt.findall("action")
        )
        if has_send:
            for data_el in flt.findall("data"):
                mt = data_el.get(_attr("mimeType"))
                if mt:
                    existing_send_mimes.add(mt)

    for mime in SHARE_MIME_TYPES:
        if mime in existing_send_mimes:
            continue
        flt = ET.SubElement(target_activity, "intent-filter")
        act_el = ET.SubElement(flt, "action")
        act_el.set(_attr("name"), "android.intent.action.SEND")
        cat_el = ET.SubElement(flt, "category")
        cat_el.set(_attr("name"), "android.intent.category.DEFAULT")
        data_el = ET.SubElement(flt, "data")
        data_el.set(_attr("mimeType"), mime)

    ET.indent(tree, space="    ")
    tree.write(manifest_path, encoding="utf-8", xml_declaration=True)


def patch_java_sources(android_dir: Path) -> tuple[Path, Path]:
    java_root = android_dir / "app" / "src" / "main" / "java"
    matches = list(java_root.rglob("MainActivity.java")) if java_root.is_dir() else []
    if not matches:
        raise FileNotFoundError(f"MainActivity.java not found under {java_root}")
    activity_path = matches[0]
    original = activity_path.read_text(encoding="utf-8")
    pkg_match = re.search(r"^\s*package\s+([a-zA-Z0-9_.]+)\s*;", original, re.MULTILINE)
    if not pkg_match:
        raise ValueError(f"Could not detect Java package in {activity_path}")
    package_name = pkg_match.group(1)

    plugin_path = activity_path.parent / "BackTraceSharePlugin.java"
    plugin_path.write_text(
        SHARE_PLUGIN_TEMPLATE.replace("__PACKAGE__", package_name),
        encoding="utf-8",
    )
    activity_path.write_text(
        MAIN_ACTIVITY_TEMPLATE.replace("__PACKAGE__", package_name),
        encoding="utf-8",
    )
    return plugin_path, activity_path


def patch_build_gradle(gradle_path: Path, version_code: int, version_name: str) -> None:
    if not gradle_path.is_file():
        raise FileNotFoundError(f"app/build.gradle not found: {gradle_path}")
    content = gradle_path.read_text(encoding="utf-8")

    content, vc_count = re.subn(
        r"\bversionCode\s+\d+",
        f"versionCode {int(version_code)}",
        content,
        count=1,
    )
    if vc_count == 0:
        raise ValueError("Could not locate versionCode in app/build.gradle")

    safe_vname = re.sub(r"[^0-9A-Za-z._+-]", "", version_name) or "1.0.3"
    content, vn_count = re.subn(
        r'\bversionName\s+"[^"]*"',
        f'versionName "{safe_vname}"',
        content,
        count=1,
    )
    if vn_count == 0:
        raise ValueError("Could not locate versionName in app/build.gradle")

    if 'storeType "PKCS12"' not in content:
        bt_match = re.search(r"\n(\s*)buildTypes\s*\{", content)
        if not bt_match:
            raise ValueError("Could not locate buildTypes block in app/build.gradle")
        insert_pos = bt_match.start()
        content = content[:insert_pos] + "\n" + SIGNING_CONFIG_BLOCK + content[insert_pos:]

    if "signingConfig signingConfigs.release" not in content:
        rel_match = re.search(r"(buildTypes\s*\{[\s\S]*?\brelease\s*\{)", content)
        if not rel_match:
            raise ValueError("Could not locate buildTypes.release block in app/build.gradle")
        insert_pos = rel_match.end()
        content = content[:insert_pos] + "\n" + RELEASE_SIGNING_LINE + content[insert_pos:]

    gradle_path.write_text(content, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Patch Capacitor Android project for BackTrace.")
    parser.add_argument("--android-dir", required=True, help="Path to Capacitor android/ directory")
    parser.add_argument("--version-code", type=int, default=100001, help="Monotonic Android versionCode")
    parser.add_argument("--version-name", default="1.0.3", help="Android versionName")
    args = parser.parse_args(argv)

    android_dir = Path(args.android_dir).resolve()
    manifest_path = android_dir / "app" / "src" / "main" / "AndroidManifest.xml"
    gradle_path = android_dir / "app" / "build.gradle"

    patch_manifest(manifest_path)
    plugin_path, activity_path = patch_java_sources(android_dir)
    patch_build_gradle(gradle_path, args.version_code, args.version_name)

    print(f"Patched manifest: {manifest_path}")
    print(f"Wrote plugin:     {plugin_path}")
    print(f"Patched activity: {activity_path}")
    print(f"Patched gradle:   {gradle_path} (versionCode={args.version_code}, versionName={args.version_name})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
