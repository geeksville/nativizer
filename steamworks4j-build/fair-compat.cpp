// fair-compat.cpp -- JNI functions the FAIR steamworks4j-1.10.2 build declares
// but upstream steamworks4j 1.10.0 does not implement.
//
// The depot ships a private superset of upstream: 18 extra Java_* entry points
// (SteamNetworkingMessages, Steam Input action-set layers, achievement unlock
// times, gamepad text input, SteamApps/SteamNetworkingUtils callbacks). The
// game's Java classes call them by name, so the ARM64 JNI must export them.
//
// Implemented for real: SteamUserStats unlock times, the SteamUtils gamepad
// text-input trio, and the SteamController action-set-layer calls.
// Left as safe no-ops (single-player is unaffected): SteamNetworkingMessages
// (multiplayer), the SteamApps callback, and the SteamNetworkingUtils debug
// callback. See doc/plans/steamworks4j.md.
#include <jni.h>
#include <steam/steam_api.h>
#include <steam/isteaminput.h>

extern "C" {

// --- SteamUserStats: FAIR's getAchievementAndUnlockTime ---------------------
JNIEXPORT jboolean JNICALL
Java_com_codedisaster_steamworks_SteamUserStatsNative_getAchievementAndUnlockTime(
    JNIEnv* env, jclass, jstring name, jbooleanArray achieved, jlongArray unlockTime) {
    const char* pchName = env->GetStringUTFChars(name, 0);
    bool unlocked = false;
    uint32 time = 0;
    bool ok = SteamUserStats()->GetAchievementAndUnlockTime(pchName, &unlocked, &time);
    env->ReleaseStringUTFChars(name, pchName);
    if (ok) {
        jboolean achievedValue = unlocked ? JNI_TRUE : JNI_FALSE;
        jlong timeValue = (jlong) time;
        env->SetBooleanArrayRegion(achieved, 0, 1, &achievedValue);
        env->SetLongArrayRegion(unlockTime, 0, 1, &timeValue);
    }
    return ok ? JNI_TRUE : JNI_FALSE;
}

// --- SteamUtils: FAIR adds the gamepad text input trio ----------------------
JNIEXPORT jboolean JNICALL
Java_com_codedisaster_steamworks_SteamUtilsNative_showGamepadTextInput(
    JNIEnv* env, jclass, jint mode, jint lineMode, jstring description,
    jint maxChars, jstring existingText) {
    const char* pchDescription =
        description ? env->GetStringUTFChars(description, 0) : NULL;
    const char* pchExisting =
        existingText ? env->GetStringUTFChars(existingText, 0) : NULL;
    bool ok = SteamUtils()->ShowGamepadTextInput(
        (EGamepadTextInputMode) mode, (EGamepadTextInputLineMode) lineMode,
        pchDescription ? pchDescription : "", (uint32) maxChars,
        pchExisting ? pchExisting : "");
    if (pchDescription) env->ReleaseStringUTFChars(description, pchDescription);
    if (pchExisting) env->ReleaseStringUTFChars(existingText, pchExisting);
    return ok ? JNI_TRUE : JNI_FALSE;
}

JNIEXPORT jint JNICALL
Java_com_codedisaster_steamworks_SteamUtilsNative_getEnteredGamepadTextLength(
    JNIEnv*, jclass) {
    return (jint) SteamUtils()->GetEnteredGamepadTextLength();
}

JNIEXPORT jstring JNICALL
Java_com_codedisaster_steamworks_SteamUtilsNative_getEnteredGamepadTextInput(
    JNIEnv* env, jclass, jint length) {
    uint32 capacity = length > 0 ? (uint32) length
                                 : SteamUtils()->GetEnteredGamepadTextLength();
    if (capacity == 0) {
        return env->NewStringUTF("");
    }
    char* buffer = new char[capacity + 1];
    buffer[0] = 0;
    bool ok = SteamUtils()->GetEnteredGamepadTextInput(buffer, capacity + 1);
    jstring result = env->NewStringUTF(ok ? buffer : "");
    delete[] buffer;
    return result;
}

// --- SteamController: FAIR adds action-set-layer support --------------------
JNIEXPORT void JNICALL
Java_com_codedisaster_steamworks_SteamControllerNative_activateActionSetLayer(
    JNIEnv*, jclass, jlong controller, jlong actionSetLayer) {
    SteamInput()->ActivateActionSetLayer((InputHandle_t) controller,
                                         (InputActionSetHandle_t) actionSetLayer);
}

JNIEXPORT void JNICALL
Java_com_codedisaster_steamworks_SteamControllerNative_deactivateActionSetLayer(
    JNIEnv*, jclass, jlong controller, jlong actionSetLayer) {
    SteamInput()->DeactivateActionSetLayer((InputHandle_t) controller,
                                           (InputActionSetHandle_t) actionSetLayer);
}

JNIEXPORT void JNICALL
Java_com_codedisaster_steamworks_SteamControllerNative_deactivateAllActionSetLayers(
    JNIEnv*, jclass, jlong controller) {
    SteamInput()->DeactivateAllActionSetLayers((InputHandle_t) controller);
}

JNIEXPORT jint JNICALL
Java_com_codedisaster_steamworks_SteamControllerNative_getActiveActionSetLayers(
    JNIEnv* env, jclass, jlong controller, jlongArray layers) {
    InputActionSetHandle_t handles[64];
    int count = SteamInput()->GetActiveActionSetLayers((InputHandle_t) controller, handles);
    if (count < 0) count = 0;
    if (count > 64) count = 64;
    if (layers && count > 0) {
        jsize capacity = env->GetArrayLength(layers);
        jsize writable = count < capacity ? count : capacity;
        jlong values[64];
        for (jsize i = 0; i < writable; ++i) values[i] = (jlong) handles[i];
        env->SetLongArrayRegion(layers, 0, writable, values);
        if (writable < count) count = writable;
    }
    return (jint) count;
}

// --- SteamApps callback: the game does not need app-change events -----------
JNIEXPORT jlong JNICALL
Java_com_codedisaster_steamworks_SteamAppsNative_createCallback(
    JNIEnv*, jclass, jobject) {
    return 0;
}

// --- SteamNetworkingUtils: debug callback only, safe to ignore --------------
JNIEXPORT jlong JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingUtilsNative_createCallback(
    JNIEnv*, jclass, jobject) {
    return 0;
}

JNIEXPORT void JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingUtilsNative_enableDebugOutputHook(
    JNIEnv*, jclass, jlong, jboolean, jint) {
}

// --- SteamNetworkingMessages: no-op (multiplayer over Steam P2P) ------------
// Single-player never calls these; multiplayer will not work until a real
// implementation is added. Returning failure/zero is safe for the callers.
JNIEXPORT jboolean JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingMessagesNative_acceptSessionWithUser(
    JNIEnv*, jclass, jlong) {
    return JNI_FALSE;
}

JNIEXPORT jboolean JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingMessagesNative_closeChannelWithUser(
    JNIEnv*, jclass, jlong, jint) {
    return JNI_FALSE;
}

JNIEXPORT jboolean JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingMessagesNative_closeSessionWithUser(
    JNIEnv*, jclass, jlong) {
    return JNI_FALSE;
}

JNIEXPORT jlong JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingMessagesNative_createCallback(
    JNIEnv*, jclass, jobject) {
    return 0;
}

JNIEXPORT jint JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingMessagesNative_receiveMessagesOnChannel(
    JNIEnv*, jclass, jint, jobjectArray, jint) {
    return 0;
}

JNIEXPORT void JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingMessagesNative_releaseMessage(
    JNIEnv*, jclass, jlong) {
}

JNIEXPORT jint JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingMessagesNative_sendMessageToUser(
    JNIEnv*, jclass, jlong, jobject, jint, jint, jint, jint) {
    return 1;  // SteamResult failure: this stub does not carry traffic.
}

}  // extern "C"

