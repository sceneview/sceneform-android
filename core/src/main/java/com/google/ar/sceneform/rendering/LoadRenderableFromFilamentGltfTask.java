package com.google.ar.sceneform.rendering;

import android.content.Context;
import android.net.Uri;
import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import com.google.android.filament.gltfio.ResourceLoader;
import com.google.ar.sceneform.utilities.Preconditions;
import com.google.ar.sceneform.utilities.SceneformBufferUtils;
import java.io.InputStream;
import java.net.URI;
import java.nio.ByteBuffer;
import java.util.concurrent.Callable;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;
import java.util.function.Function;

/** Task for initializing a renderable with glTF data loaded with gltfio. */
@SuppressWarnings({"AndroidApiChecker", "FutureReturnValueIgnored"}) // CompletableFuture
public class LoadRenderableFromFilamentGltfTask<T extends Renderable> {
  private static final String TAG = LoadRenderableFromFilamentGltfTask.class.getSimpleName();
  private final T renderable;
  private final RenderableInternalFilamentAssetData renderableData;

  LoadRenderableFromFilamentGltfTask(
      T renderable,
      Context context,
      @Nullable Uri sourceUri,
      @Nullable Function<String, Uri> urlResolver) {
    this.renderable = renderable;
    IRenderableInternalData data = renderable.getRenderableData();
    if (data instanceof RenderableInternalFilamentAssetData) {
      this.renderableData =
          (com.google.ar.sceneform.rendering.RenderableInternalFilamentAssetData) data;
    } else {
      throw new IllegalStateException("Expected task type " + TAG);
    }
    this.renderableData.resourceLoader =
        new ResourceLoader(EngineInstance.getEngine().getFilamentEngine());
    this.renderableData.urlResolver =
        missingPath ->
            // A stream has no location: look for its external resources in the assets folder.
            sourceUri == null && urlResolver == null
                ? Uri.parse(missingPath)
                : getUriFromMissingResource(sourceUri, missingPath, urlResolver);
    this.renderableData.context = context.getApplicationContext();
    this.renderable.getId().update();
  }

  /** Returns {@link CompletableFuture} for a new {@link Renderable}. */
  @SuppressWarnings({"AndroidApiChecker"})
  public CompletableFuture<T> downloadAndProcessRenderable(
      Callable<InputStream> inputStreamCreator) {

    return CompletableFuture.supplyAsync(
            // Download byte buffer via thread pool
            () -> {
              try {
                byte[] bytes =
                    SceneformBufferUtils.inputStreamCallableToByteArray(inputStreamCreator);
                checkIsGltf(bytes);
                return bytes;
              } catch (Exception e) {
                throw new CompletionException(e);
              }
            },
            ThreadPools.getThreadPoolExecutor())
        .thenApplyAsync(
            gltfByteBuffer -> {
              // Check for glb header
              this.renderableData.isGltfBinary = gltfByteBuffer[0] == 0x67
                      && gltfByteBuffer[1] == 0x6C
                      && gltfByteBuffer[2] == 0x54
                      && gltfByteBuffer[3] == 0x46;
              this.renderableData.gltfByteBuffer = ByteBuffer.wrap(gltfByteBuffer);
              return renderable;
            },
            ThreadPools.getMainExecutor());
  }

  /**
   * Rejects anything but glTF here, so the caller gets an error in its future. Past this point
   * Filament would fail while the model is attached to a node, which crashes the app.
   */
  static void checkIsGltf(@Nullable byte[] bytes) {
    int i = 0;
    while (bytes != null && i < bytes.length && (bytes[i] <= ' ')) {
      i++; // White space, and the UTF-8 byte order mark (negative bytes), before the JSON.
    }
    boolean isJson = bytes != null && i < bytes.length && bytes[i] == '{';
    boolean isBinary =
        bytes != null
            && bytes.length > 4
            && bytes[0] == 'g'
            && bytes[1] == 'l'
            && bytes[2] == 'T'
            && bytes[3] == 'F';
    if (!isJson && !isBinary) {
      throw new IllegalArgumentException(
          "Not a glTF file. Sceneform loads .glb and .gltf models: convert .sfb, .sfa, .obj or .fbx"
              + " models to .glb, for example with Blender.");
    }
  }

  @NonNull
  static Uri getUriFromMissingResource(
      @NonNull Uri parentUri,
      @NonNull String missingResource,
      @Nullable Function<String, Uri> urlResolver) {

    if (urlResolver != null) {
      return urlResolver.apply(missingResource);
    }

    if (missingResource.startsWith("/")) {
      missingResource = missingResource.substring(1);
    }

    // Ensure encoding.
    Uri decodedMissingResUri = Uri.parse(Uri.decode(missingResource));

    if (decodedMissingResUri.getScheme() != null) {
      throw new AssertionError(
          String.format(
              "Resource path contains a scheme but should be relative, uri: (%s)",
              decodedMissingResUri));
    }

    // Build uri to missing resource.
    String decodedMissingResPath = Preconditions.checkNotNull(decodedMissingResUri.getPath());
    Uri decodedParentUri = Uri.parse(Uri.decode(parentUri.toString()));
    Uri uri = decodedParentUri.buildUpon().appendPath("..").appendPath(decodedMissingResPath).build();
    // Normalize and return Uri.
    return Uri.parse(Uri.decode(URI.create(uri.toString()).normalize().toString()));
  }
}
