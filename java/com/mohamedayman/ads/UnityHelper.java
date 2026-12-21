package com.mohamedayman.ads;

import android.app.Activity;

import com.unity3d.ads.IUnityAdsInitializationListener;
import com.unity3d.ads.IUnityAdsLoadListener;
import com.unity3d.ads.IUnityAdsShowListener;
import com.unity3d.ads.UnityAds;
import com.unity3d.ads.UnityAdsShowOptions;

/** Bridge between Python (pyjnius) and the Unity Ads rewarded video. Same events as RewardedHelper. */
public class UnityHelper {

    private static boolean ready = false;
    private static boolean started = false;

    public static void init(final Activity activity, final String gameId, final boolean testMode,
                            final RewardedHelper.Listener listener) {
        activity.runOnUiThread(new Runnable() {
            @Override
            public void run() {
                if (UnityAds.isInitialized()) {
                    listener.onEvent("inited", "");
                    return;
                }
                if (started) {
                    return;
                }
                started = true;
                UnityAds.initialize(activity.getApplicationContext(), gameId, testMode,
                        new IUnityAdsInitializationListener() {
                            @Override
                            public void onInitializationComplete() {
                                listener.onEvent("inited", "");
                            }

                            @Override
                            public void onInitializationFailed(UnityAds.UnityAdsInitializationError error,
                                                               String message) {
                                started = false;
                                listener.onEvent("load_failed", "init " + error + ": " + message);
                            }
                        });
            }
        });
    }

    public static void load(final Activity activity, final String placement,
                            final RewardedHelper.Listener listener) {
        activity.runOnUiThread(new Runnable() {
            @Override
            public void run() {
                if (!UnityAds.isInitialized()) {
                    listener.onEvent("load_failed", "not initialized yet");
                    return;
                }
                UnityAds.load(placement, new IUnityAdsLoadListener() {
                    @Override
                    public void onUnityAdsAdLoaded(String id) {
                        ready = true;
                        listener.onEvent("loaded", "");
                    }

                    @Override
                    public void onUnityAdsFailedToLoad(String id, UnityAds.UnityAdsLoadError error,
                                                       String message) {
                        ready = false;
                        listener.onEvent("load_failed", error + ": " + message);
                    }
                });
            }
        });
    }

    public static void show(final Activity activity, final String placement,
                            final RewardedHelper.Listener listener) {
        activity.runOnUiThread(new Runnable() {
            @Override
            public void run() {
                if (!ready) {
                    listener.onEvent("not_ready", "");
                    return;
                }
                ready = false;
                UnityAds.show(activity, placement, new UnityAdsShowOptions(), new IUnityAdsShowListener() {
                    @Override
                    public void onUnityAdsShowFailure(String id, UnityAds.UnityAdsShowError error,
                                                      String message) {
                        listener.onEvent("show_failed", error + ": " + message);
                    }

                    @Override
                    public void onUnityAdsShowStart(String id) { }

                    @Override
                    public void onUnityAdsShowClick(String id) { }

                    @Override
                    public void onUnityAdsShowComplete(String id,
                                                       UnityAds.UnityAdsShowCompletionState state) {
                        boolean earned = state == UnityAds.UnityAdsShowCompletionState.COMPLETED;
                        listener.onEvent("dismissed", earned ? "1" : "0");
                    }
                });
            }
        });
    }
}
