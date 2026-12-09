from pathlib import Path

java_root = Path("android/app/src/main/java")
mains = list(java_root.rglob("MainActivity.java")) + list(java_root.rglob("MainActivity.kt"))
if len(mains) != 1:
    raise SystemExit("Expected exactly one generated MainActivity file; found " + str(len(mains)))

main = mains[0]
package = ".".join(main.relative_to(java_root).parent.parts)
plugin = main.parent / "NativeVideoExportPlugin.java"

plugin_source = r'''package __PACKAGE__;

import android.content.ContentValues;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.os.ParcelFileDescriptor;
import android.provider.MediaStore;
import android.util.Base64;

import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

import java.io.FileOutputStream;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;

@CapacitorPlugin(name = "NativeVideoExport")
public class NativeVideoExportPlugin extends Plugin {
    private Uri outputUri;
    private ParcelFileDescriptor descriptor;
    private FileOutputStream outputStream;
    private FileChannel outputChannel;

    @PluginMethod
    public synchronized void start(PluginCall call) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q) {
            call.reject("Direct Movies-folder streaming requires Android 10 or newer.");
            return;
        }
        if (outputUri != null) {
            call.reject("Another video export is already writing to storage.");
            return;
        }

        String filename = call.getString("filename");
        if (filename == null || filename.trim().isEmpty()) {
            call.reject("A video filename is required.");
            return;
        }
        filename = filename.replaceAll("[\\\\/:*?\"<>|]", "_");

        try {
            ContentValues values = new ContentValues();
            values.put(MediaStore.Video.Media.DISPLAY_NAME, filename);
            values.put(MediaStore.Video.Media.MIME_TYPE, "video/mp4");
            values.put(
                MediaStore.Video.Media.RELATIVE_PATH,
                Environment.DIRECTORY_MOVIES + "/AutoFrameLite"
            );
            values.put(MediaStore.Video.Media.IS_PENDING, 1);

            Uri uri = getContext().getContentResolver().insert(
                MediaStore.Video.Media.EXTERNAL_CONTENT_URI,
                values
            );
            if (uri == null) {
                call.reject("Android could not create Movies/AutoFrameLite output.");
                return;
            }

            ParcelFileDescriptor pfd = getContext().getContentResolver().openFileDescriptor(uri, "rw");
            if (pfd == null) {
                getContext().getContentResolver().delete(uri, null, null);
                call.reject("Android could not open the output video for writing.");
                return;
            }

            outputUri = uri;
            descriptor = pfd;
            outputStream = new FileOutputStream(pfd.getFileDescriptor());
            outputChannel = outputStream.getChannel();

            JSObject result = new JSObject();
            result.put("uri", uri.toString());
            call.resolve(result);
        } catch (Exception error) {
            closeOutput();
            if (outputUri != null) {
                getContext().getContentResolver().delete(outputUri, null, null);
                outputUri = null;
            }
            call.reject("Could not start direct video export: " + error.getMessage(), error);
        }
    }

    @PluginMethod
    public synchronized void write(PluginCall call) {
        if (outputChannel == null) {
            call.reject("No active video export is open.");
            return;
        }
        String encoded = call.getString("data");
        Long positionValue = call.getLong("position");
        if (encoded == null || positionValue == null || positionValue < 0) {
            call.reject("Video data and a valid file position are required.");
            return;
        }

        try {
            byte[] bytes = Base64.decode(encoded, Base64.NO_WRAP);
            outputChannel.position(positionValue);
            ByteBuffer buffer = ByteBuffer.wrap(bytes);
            while (buffer.hasRemaining()) {
                outputChannel.write(buffer);
            }
            JSObject result = new JSObject();
            result.put("written", bytes.length);
            call.resolve(result);
        } catch (Exception error) {
            call.reject("Could not write an MP4 data chunk: " + error.getMessage(), error);
        }
    }

    @PluginMethod
    public synchronized void finish(PluginCall call) {
        if (outputUri == null || outputChannel == null) {
            call.reject("No active video export is available to finish.");
            return;
        }

        Uri uri = outputUri;
        try {
            long fileSize = outputChannel.size();
            outputChannel.force(true);
            closeOutput();

            ContentValues values = new ContentValues();
            values.put(MediaStore.Video.Media.IS_PENDING, 0);
            int updated = getContext().getContentResolver().update(uri, values, null, null);
            if (updated <= 0) {
                getContext().getContentResolver().delete(uri, null, null);
                outputUri = null;
                call.reject("Android could not publish the completed MP4.");
                return;
            }

            outputUri = null;
            JSObject result = new JSObject();
            result.put("uri", uri.toString());
            result.put("fileSize", fileSize);
            call.resolve(result);
        } catch (Exception error) {
            closeOutput();
            getContext().getContentResolver().delete(uri, null, null);
            outputUri = null;
            call.reject("Could not finalize the MP4 file: " + error.getMessage(), error);
        }
    }

    @PluginMethod
    public synchronized void abort(PluginCall call) {
        Uri uri = outputUri;
        closeOutput();
        if (uri != null) {
            getContext().getContentResolver().delete(uri, null, null);
            outputUri = null;
        }
        call.resolve();
    }

    private void closeOutput() {
        try { if (outputChannel != null) outputChannel.close(); } catch (Exception ignored) {}
        try { if (outputStream != null) outputStream.close(); } catch (Exception ignored) {}
        try { if (descriptor != null) descriptor.close(); } catch (Exception ignored) {}
        outputChannel = null;
        outputStream = null;
        descriptor = null;
    }
}
'''
plugin.write_text(plugin_source.replace("__PACKAGE__", package))

if main.suffix == ".java":
    text = main.read_text()
    if "registerPlugin(NativeVideoExportPlugin.class)" not in text:
        if "import android.os.Bundle;" not in text:
            text = text.replace(
                "package " + package + ";",
                "package " + package + ";\n\nimport android.os.Bundle;",
                1
            )
        if "public void onCreate(Bundle savedInstanceState)" in text:
            text = text.replace(
                "super.onCreate(savedInstanceState);",
                "registerPlugin(NativeVideoExportPlugin.class);\n        super.onCreate(savedInstanceState);",
                1
            )
        else:
            text = text.replace(
                "extends BridgeActivity {",
                "extends BridgeActivity {\n    @Override\n    public void onCreate(Bundle savedInstanceState) {\n"
                "        registerPlugin(NativeVideoExportPlugin.class);\n"
                "        super.onCreate(savedInstanceState);\n    }\n",
                1
            )
    main.write_text(text)
else:
    text = main.read_text()
    if "registerPlugin(NativeVideoExportPlugin::class.java)" not in text:
        if "override fun onCreate" not in text:
            text = text.replace(
                "class MainActivity : BridgeActivity() {",
                "class MainActivity : BridgeActivity() {\n"
                "    override fun onCreate(savedInstanceState: android.os.Bundle?) {\n"
                "        registerPlugin(NativeVideoExportPlugin::class.java)\n"
                "        super.onCreate(savedInstanceState)\n"
                "    }\n",
                1
            )
        else:
            text = text.replace(
                "super.onCreate(savedInstanceState)",
                "registerPlugin(NativeVideoExportPlugin::class.java)\n        super.onCreate(savedInstanceState)",
                1
            )
    main.write_text(text)

if "registerPlugin(NativeVideoExportPlugin" not in main.read_text():
    raise SystemExit("Could not register NativeVideoExport plugin in MainActivity.")
print("Installed and registered native MediaStore streaming plugin:", plugin)
