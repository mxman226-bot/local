package com.mohamedayman.ads;

/** Only the event interface is kept here; the ads themselves come from UnityHelper. */
public class RewardedHelper {

    /** Python implements this to hear what happened. */
    public interface Listener {
        void onEvent(String name, String info);
    }
}
