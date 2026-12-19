package com.google.ar.sceneform.assets;

import android.content.Context;
import android.net.Uri;

import androidx.annotation.NonNull;

import com.google.ar.sceneform.utilities.LoadHelper;
import com.google.ar.sceneform.utilities.Preconditions;

import java.io.InputStream;
import java.util.concurrent.Callable;

/**
 * Source compatibility with the <code>com.google.ar.sceneform:assets</code> artifact of Google
 * Sceneform 1.15 to 1.17.1, which converted a glTF file to SFB on the device.
 *
 * <p>No conversion happens here: the glTF file is loaded directly, and the scale and recenter mode
 * are applied to the loaded model.
 *
 * <p>New code can skip this class:
 * <pre>
 * ModelRenderable.builder()
 *     .setSource(context, Uri.parse("model.glb"))
 *     .setIsFilamentGltf(true)
 *     .build();
 * </pre>
 *
 * @deprecated Pass the Uri to <code>ModelRenderable.builder().setSource(Context, Uri)</code>.
 */
@Deprecated
public class RenderableSource implements Callable<InputStream> {

    /** Type of the source file. Both types load the same way; it is kept for source compatibility. */
    public enum SourceType {
        /** A .gltf file with its external resources. */
        GLTF2,
        /** A self contained .glb file. */
        GLB
    }

    /** Where the origin of the model is placed. */
    public enum RecenterMode {
        /** Keep the origin of the file. */
        NONE,
        /** Put the center of the bounding box at the origin. */
        CENTER,
        /** Put the center of the bottom face of the bounding box at the origin. */
        ROOT
    }

    private final Context context;
    private final Uri uri;
    private final float scale;
    private final RecenterMode recenterMode;

    private RenderableSource(Builder builder) {
        context = Preconditions.checkNotNull(builder.context, "Parameter \"context\" was null.");
        uri = Preconditions.checkNotNull(builder.uri, "Parameter \"modelUri\" was null.");
        scale = builder.scale;
        recenterMode = builder.recenterMode;
    }

    public static Builder builder() {
        return new Builder();
    }

    /** Opens the source file. */
    @Override
    public InputStream call() throws Exception {
        return LoadHelper.fromUri(context, uri).call();
    }

    /** @hide */
    @NonNull
    public Uri getUri() {
        return uri;
    }

    /** @hide */
    public float getScale() {
        return scale;
    }

    /** @hide */
    @NonNull
    public RecenterMode getRecenterMode() {
        return recenterMode;
    }

    /** Builder for {@link RenderableSource}. */
    public static final class Builder {
        private Context context;
        private Uri uri;
        private float scale = 1.0f;
        private RecenterMode recenterMode = RecenterMode.NONE;

        public Builder setSource(Context context, Uri modelUri, SourceType sourceType) {
            this.context = context;
            this.uri = modelUri;
            return this;
        }

        /** Scales the model. Default is 1. */
        public Builder setScale(float scale) {
            this.scale = scale;
            return this;
        }

        /** Moves the origin of the model. Default is {@link RecenterMode#NONE}. */
        public Builder setRecenterMode(RecenterMode recenterMode) {
            this.recenterMode = recenterMode;
            return this;
        }

        public RenderableSource build() {
            return new RenderableSource(this);
        }
    }
}
