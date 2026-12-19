package com.google.ar.sceneform.ux;

import android.view.View;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;

/**
 * Source compatibility with Google Sceneform 1.15 to 1.17.1. Forwards to the
 * {@link InstructionsController} of the fragment.
 *
 * @deprecated Use {@link BaseArFragment#getInstructionsController()}. For example,
 * <code>getInstructionsController().setEnabled(InstructionsController.TYPE_PLANE_DISCOVERY, false)
 * </code> removes the plane discovery animation.
 */
@Deprecated
public class PlaneDiscoveryController {
    private static final int TYPE = InstructionsController.TYPE_PLANE_DISCOVERY;

    @NonNull
    private final BaseArFragment fragment;
    private boolean isRemoved = false;
    private boolean isHidden = false;

    PlaneDiscoveryController(@NonNull BaseArFragment fragment) {
        this.fragment = fragment;
    }

    /**
     * Sets the instruction view to present over the Sceneform view, or null to never show one.
     */
    public void setInstructionView(@Nullable View view) {
        isRemoved = view == null;
        InstructionsController controller = fragment.getInstructionsController();
        if (controller != null && view != null) {
            controller.setView(TYPE, view);
        }
        update();
    }

    /** Shows the instruction view until a plane is tracked. */
    public void show() {
        isHidden = false;
        update();
    }

    /** Hides the instruction view. */
    public void hide() {
        isHidden = true;
        update();
    }

    /** False once the app asked not to see the instruction view. */
    boolean allowsInstructions() {
        return !isRemoved && !isHidden;
    }

    private void update() {
        InstructionsController controller = fragment.getInstructionsController();
        if (controller != null) {
            controller.setEnabled(TYPE, allowsInstructions());
        }
    }
}
