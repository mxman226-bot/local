package com.mohamedayman.ads;

import android.app.Activity;

import com.google.android.gms.ads.AdError;
import com.google.android.gms.ads.AdRequest;
import com.google.android.gms.ads.FullScreenContentCallback;
import com.google.android.gms.ads.LoadAdError;
import com.google.android.gms.ads.MobileAds;
import com.google.android.gms.ads.OnUserEarnedRewardListener;
import com.google.android.gms.ads.initialization.InitializationStatus;
import com.google.android.gms.ads.initialization.OnInitializationCompleteListener;
import com.google.android.gms.ads.rewarded.RewardItem;
import com.google.android.gms.ads.rewarded.RewardedAd;
import com.google.android.gms.ads.rewarded.RewardedAdLoadCallback;

/** Thin bridge between Python (pyjnius) and the AdMob rewarded ad. */
public class RewardedHelper {

    /** Python implements this to hear what happened. */
    public interface Listener {
        void onEvent(String name, String info);
    }

    private static RewardedAd ad;

    public static void init(final Activity activity) {
        activity.runOnUiThread(new Runnable() {
            @Override
            public void run() {
                MobileAds.initialize(activity, new OnInitializationCompleteListener() {
                    @Override
                    public void onInitializationComplete(InitializationStatus status) { }
                });
            }
        });
    }

    public static void load(final Activity activity, final String unitId, final Listener listener) {
        activity.runOnUiThread(new Runnable() {
            @Override
            public void run() {
                RewardedAd.load(activity, unitId, new AdRequest.Builder().build(),
                        new RewardedAdLoadCallback() {
                            @Override
                            public void onAdLoaded(RewardedAd loaded) {
                                ad = loaded;
                                listener.onEvent("loaded", "");
                            }

                            @Override
                            public void onAdFailedToLoad(LoadAdError error) {
                                ad = null;
                                listener.onEvent("load_failed", String.valueOf(error.getMessage()));
                            }
                        });
            }
        });
    }

    public static void show(final Activity activity, final Listener listener) {
        activity.runOnUiThread(new Runnable() {
            @Override
            public void run() {
                if (ad == null) {
                    listener.onEvent("not_ready", "");
                    return;
                }
                final boolean[] earned = {false};
                ad.setFullScreenContentCallback(new FullScreenContentCallback() {
                    @Override
                    public void onAdDismissedFullScreenContent() {
                        ad = null;
                        listener.onEvent("dismissed", earned[0] ? "1" : "0");
                    }

                    @Override
                    public void onAdFailedToShowFullScreenContent(AdError error) {
                        ad = null;
                        listener.onEvent("show_failed", String.valueOf(error.getMessage()));
                    }
                });
                ad.show(activity, new OnUserEarnedRewardListener() {
                    @Override
                    public void onUserEarnedReward(RewardItem item) {
                        earned[0] = true;
                    }
                });
            }
        });
    }
}
