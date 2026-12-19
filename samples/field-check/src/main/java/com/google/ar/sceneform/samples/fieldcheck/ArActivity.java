package com.google.ar.sceneform.samples.fieldcheck;

import android.os.Bundle;
import android.util.Log;

import androidx.appcompat.app.AppCompatActivity;

import com.google.ar.core.Config;
import com.google.ar.core.Frame;
import com.google.ar.core.Session;
import com.google.ar.sceneform.ArSceneView;
import com.google.ar.sceneform.Node;
import com.google.ar.sceneform.math.Vector3;
import com.google.ar.sceneform.rendering.Color;
import com.google.ar.sceneform.rendering.MaterialFactory;
import com.google.ar.sceneform.rendering.ShapeFactory;

/** An app that creates its own ARCore session, as 40% of the Google Sceneform apps do. */
public class ArActivity extends AppCompatActivity {
    private static final String TAG = "FieldCheck";
    private ArSceneView view;
    private Session session;
    private int frames;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        view = new ArSceneView(this);
        setContentView(view);
        MaterialFactory.makeOpaqueWithColor(this, new Color(1f, 0.6f, 0.2f)).whenComplete((material, error) -> {
            if (error != null) {
                Log.e(TAG, "material", error);
                return;
            }
            Node node = new Node();
            node.setParent(view.getScene().getCamera());
            node.setLocalPosition(new Vector3(0f, 0f, -1f));
            node.setRenderable(ShapeFactory.makeSphere(0.2f, Vector3.zero(), material));
        });
        view.getScene().addOnUpdateListener(time -> {
            frames++;
            Frame frame = view.getArFrame();
            if (frame != null && frames % 60 == 0) {
                Log.i(TAG, "ar frames=" + frames + " tracking=" + frame.getCamera().getTrackingState()
                        + " sessionLight=" + session.getConfig().getLightEstimationMode()
                        + " estimate=" + frame.getLightEstimate().getState());
            }
        });
    }

    @Override
    protected void onResume() {
        super.onResume();
        try {
            if (session == null) {
                session = new Session(this);
                Config config = new Config(session);
                config.setUpdateMode(Config.UpdateMode.LATEST_CAMERA_IMAGE);
                session.configure(config);
                view.setSession(session);
            }
            view.resume();
            Log.i(TAG, "ar resumed");
        } catch (Exception e) {
            Log.e(TAG, "ar session", e);
        }
    }

    @Override
    protected void onPause() {
        super.onPause();
        view.pause();
    }
}
