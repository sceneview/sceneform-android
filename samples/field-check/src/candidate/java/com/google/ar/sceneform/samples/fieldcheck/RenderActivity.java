package com.google.ar.sceneform.samples.fieldcheck;

import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.system.Os;
import android.system.OsConstants;
import android.util.Log;
import android.widget.TextView;

import androidx.appcompat.app.AppCompatActivity;

import com.google.ar.core.exceptions.CameraNotAvailableException;
import com.google.ar.sceneform.Node;
import com.google.ar.sceneform.SceneView;
import com.google.ar.sceneform.assets.RenderableSource;
import com.google.ar.sceneform.collision.Box;
import com.google.ar.sceneform.math.Vector3;
import com.google.ar.sceneform.rendering.Color;
import com.google.ar.sceneform.rendering.MaterialFactory;
import com.google.ar.sceneform.rendering.ModelRenderable;
import com.google.ar.sceneform.rendering.Renderable;
import com.google.ar.sceneform.rendering.ShapeFactory;
import com.google.ar.sceneform.rendering.ViewRenderable;

/** Renders without a camera: the same model through Google's API and ours, a shape, a view. */
public class RenderActivity extends AppCompatActivity {
    private static final String TAG = "FieldCheck";
    private SceneView view;
    private int frames;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        Log.i(TAG, "api=" + Build.VERSION.SDK_INT + " page_size=" + Os.sysconf(OsConstants._SC_PAGESIZE));
        view = new SceneView(this);
        setContentView(view);

        // Google Sceneform 1.15 to 1.17.1 code, unchanged.
        ModelRenderable.builder()
                .setSource(this, RenderableSource.builder()
                        .setSource(this, Uri.parse("models/cube.glb"), RenderableSource.SourceType.GLB)
                        .setScale(0.2f)
                        .setRecenterMode(RenderableSource.RecenterMode.ROOT)
                        .build())
                .setRegistryId("models/cube.glb")
                .build()
                .whenComplete((r, e) -> place("renderable_source", r, e, -0.45f, 0.5f, 1f));
        ModelRenderable.builder()
                .setSource(this, RenderableSource.builder()
                        .setSource(this, Uri.parse("models/cube.glb"), RenderableSource.SourceType.GLB)
                        .setScale(0.2f)
                        .setRecenterMode(RenderableSource.RecenterMode.CENTER)
                        .build())
                .setRegistryId("models/cube.glb#center")
                .build()
                .whenComplete((r, e) -> place("renderable_source_center", r, e, -0.45f, 1.1f, 1f));
        ModelRenderable.builder()
                .setSource(this, Uri.parse("models/cube.glb"))
                .build()
                .whenComplete((r, e) -> place("uri", r, e, 0.45f, 0.5f, 0.2f));
        MaterialFactory.makeOpaqueWithColor(this, new Color(1f, 0.2f, 0.1f))
                .whenComplete((m, e) -> place("shape", e == null
                        ? ShapeFactory.makeSphere(0.2f, Vector3.zero(), m) : null, e, -0.45f, -0.6f, 1f));
        TextView text = new TextView(this);
        text.setText("16 KB");
        text.setBackgroundColor(0xFFFFFFFF);
        ViewRenderable.builder().setView(this, text).build()
                .whenComplete((r, e) -> place("view", r, e, 0.45f, -0.6f, 1f));
        // Andy from Google's samples (Apache 2.0), compiled to .sfb by their plugin, converted back by tools/sfb2glb.py.
        ModelRenderable.builder()
                .setSource(this, RenderableSource.builder()
                        .setSource(this, Uri.parse("models/andy_from_sfb.glb"), RenderableSource.SourceType.GLB)
                        .build())
                .build()
                .whenComplete((r, e) -> place("converted_sfb", r, e, 0f, -0.1f, 2f));
        // A real .sfb file, which comes with the library.
        ModelRenderable.builder()
                .setSource(this, getResources().getIdentifier("sceneform_default_light_probe", "raw", getPackageName()))
                .build()
                .whenComplete((r, e) -> Log.i(TAG, "sfb loaded=" + (r != null) + " error=" + e));

        view.getScene().addOnUpdateListener(time -> {
            if (++frames % 60 == 0) Log.i(TAG, "render frames=" + frames);
        });
    }

    private void place(String name, Renderable renderable, Throwable error, float x, float y, float scale) {
        if (error != null) {
            Log.e(TAG, name + " FAILED", error);
            return;
        }
        Node node = new Node();
        node.setLocalPosition(new Vector3(x, y, -2f));
        node.setLocalScale(new Vector3(scale, scale, scale));
        node.setRenderable(renderable);
        view.getScene().addChild(node);
        String box = renderable.getCollisionShape() instanceof Box
                ? ((Box) renderable.getCollisionShape()).getSize() + " center " + ((Box) renderable.getCollisionShape()).getCenter() : "-";
        Log.i(TAG, name + " loaded, collision box " + box);
    }

    @Override
    protected void onResume() {
        super.onResume();
        try {
            view.resume();
        } catch (CameraNotAvailableException e) {
            Log.e(TAG, "resume", e);
        }
    }

    @Override
    protected void onPause() {
        super.onPause();
        view.pause();
    }
}
