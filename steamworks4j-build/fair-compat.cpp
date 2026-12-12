// fair-compat.cpp -- JNI functions the FAIR steamworks4j-1.10.2 build declares
// but upstream steamworks4j 1.10.0 does not implement.
//
// The depot ships a private superset of upstream: 18 extra Java_* entry points
// (SteamNetworkingMessages, Steam Input action-set layers, achievement unlock
// times, gamepad text input, SteamApps/SteamNetworkingUtils callbacks). The
// game's Java classes call them by name, so the ARM64 JNI must export them.
//
// The implementations follow the Intel FAIR binary: its JNI entry points were
// disassembled (r2/objdump) and the C++ callback classes are reconstructed
// from the exported RTTI symbols and the Java *CallbackAdapter contracts.
// See doc/plans/steamworks4j.md.
#include <jni.h>
#include <steam/steam_api.h>
#include <steam/isteaminput.h>
#include <vector>

#include "SteamCallbackAdapter.h"

// --- callbacks (C++) --------------------------------------------------------
// Pattern mirrors upstream's SteamUtilsCallback: a SteamCallbackAdapter plus
// CCallback members, dispatching to the adapter object the Java layer passes.

class SteamAppsCallback : public SteamCallbackAdapter {
public:
    SteamAppsCallback(JNIEnv* env, jobject callback)
        : SteamCallbackAdapter(env, callback)
        , m_callbackDlcInstalled(this, &SteamAppsCallback::onDLCInstalled) {
    }

    void onDLCInstalled(DlcInstalled_t* callback) {
        invokeCallback({
            callVoidMethod(env, "onDLCInstalled", "(I)V", (jint) callback->m_nAppID);
        });
    }

private:
    CCallback<SteamAppsCallback, DlcInstalled_t, false> m_callbackDlcInstalled;
};

class SteamNetworkingMessagesCallback : public SteamCallbackAdapter {
public:
    SteamNetworkingMessagesCallback(JNIEnv* env, jobject callback)
        : SteamCallbackAdapter(env, callback)
        , m_callbackSessionRequest(this, &SteamNetworkingMessagesCallback::onSessionRequest)
        , m_callbackSessionFailed(this, &SteamNetworkingMessagesCallback::onSessionFailed) {
    }

    void onSessionRequest(SteamNetworkingMessagesSessionRequest_t* callback) {
        invokeCallback({
            callVoidMethod(env, "onSteamNetworkingMessagesSessionRequest", "(J)V",
                (jlong) callback->m_identityRemote.GetSteamID64());
        });
    }

    void onSessionFailed(SteamNetworkingMessagesSessionFailed_t* callback) {
        invokeCallback({
            callVoidMethod(env, "onSteamNetworkingMessagesSessionFailed", "(J)V",
                (jlong) callback->m_info.m_identityRemote.GetSteamID64());
        });
    }

private:
    CCallback<SteamNetworkingMessagesCallback, SteamNetworkingMessagesSessionRequest_t, false>
        m_callbackSessionRequest;
    CCallback<SteamNetworkingMessagesCallback, SteamNetworkingMessagesSessionFailed_t, false>
        m_callbackSessionFailed;
};

class SteamNetworkingUtilsCallback : public SteamCallbackAdapter {
public:
    SteamNetworkingUtilsCallback(JNIEnv* env, jobject callback)
        : SteamCallbackAdapter(env, callback) {
    }

    void enableDebugOutputHook(bool enabled, int detail);

    void onDebugOutput(int type, const char* text) {
        invokeCallback({
            callVoidMethod(env, "onDebugOutput", "(ILjava/lang/String;)V",
                (jint) type, env->NewStringUTF(text));
        });
    }
};

static SteamNetworkingUtilsCallback* s_debugHookInstance = NULL;

extern "C" void SteamAPIDebugOutputTextHook(
    ESteamNetworkingSocketsDebugOutputType type, const char* text) {
    if (s_debugHookInstance != NULL) {
        s_debugHookInstance->onDebugOutput((int) type, text);
    }
}

void SteamNetworkingUtilsCallback::enableDebugOutputHook(bool enabled, int detail) {
    s_debugHookInstance = enabled ? this : NULL;
    SteamNetworkingUtils()->SetDebugOutputFunction(
        (ESteamNetworkingSocketsDebugOutputType) detail,
        enabled ? &SteamAPIDebugOutputTextHook : NULL);
}

// The Java layer passes a raw SteamID64; the native API wants an identity.
static SteamNetworkingIdentity identityFromSteamID(jlong steamID) {
    SteamNetworkingIdentity identity;
    identity.Clear();
    identity.SetSteamID64((uint64) steamID);
    return identity;
}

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

// The Intel build passes the Java `int` straight through as the API's buffer
// size (`GetEnteredGamepadTextInput(buf, length)`) and returns NULL when the
// call fails. Allocating `length` bytes is the safe equivalent of its fixed
// 1040-byte stack buffer (it does not bound-check `length`).
JNIEXPORT jstring JNICALL
Java_com_codedisaster_steamworks_SteamUtilsNative_getEnteredGamepadTextInput(
    JNIEnv* env, jclass, jint length) {
    if (length <= 0) {
        return NULL;
    }
    std::vector<char> buffer((size_t) length, 0);
    bool ok = SteamUtils()->GetEnteredGamepadTextInput(buffer.data(), (uint32) length);
    return ok ? env->NewStringUTF(buffer.data()) : NULL;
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

// --- SteamApps callback -----------------------------------------------------
JNIEXPORT jlong JNICALL
Java_com_codedisaster_steamworks_SteamAppsNative_createCallback(
    JNIEnv* env, jclass, jobject callback) {
    return (jlong) new SteamAppsCallback(env, callback);
}

// --- SteamNetworkingUtils: debug output hook --------------------------------
JNIEXPORT jlong JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingUtilsNative_createCallback(
    JNIEnv* env, jclass, jobject callback) {
    return (jlong) new SteamNetworkingUtilsCallback(env, callback);
}

JNIEXPORT void JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingUtilsNative_enableDebugOutputHook(
    JNIEnv*, jclass, jlong callback, jboolean enabled, jint detail) {
    if (callback != 0) {
        ((SteamNetworkingUtilsCallback*) callback)->enableDebugOutputHook(
            enabled != JNI_FALSE, (int) detail);
    }
}

// --- SteamNetworkingMessages: Steam P2P datagrams ---------------------------
JNIEXPORT jlong JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingMessagesNative_createCallback(
    JNIEnv* env, jclass, jobject callback) {
    return (jlong) new SteamNetworkingMessagesCallback(env, callback);
}

JNIEXPORT jboolean JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingMessagesNative_acceptSessionWithUser(
    JNIEnv*, jclass, jlong steamID) {
    return SteamNetworkingMessages()->AcceptSessionWithUser(identityFromSteamID(steamID))
        ? JNI_TRUE : JNI_FALSE;
}

JNIEXPORT jboolean JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingMessagesNative_closeSessionWithUser(
    JNIEnv*, jclass, jlong steamID) {
    return SteamNetworkingMessages()->CloseSessionWithUser(identityFromSteamID(steamID))
        ? JNI_TRUE : JNI_FALSE;
}

JNIEXPORT jboolean JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingMessagesNative_closeChannelWithUser(
    JNIEnv*, jclass, jlong steamID, jint channel) {
    return SteamNetworkingMessages()->CloseChannelWithUser(
        identityFromSteamID(steamID), (int) channel) ? JNI_TRUE : JNI_FALSE;
}

JNIEXPORT jint JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingMessagesNative_sendMessageToUser(
    JNIEnv* env, jclass, jlong steamID, jobject data, jint offset,
    jint length, jint sendFlags, jint channel) {
    if (data == NULL) {
        return (jint) k_EResultInvalidParam;
    }
    void* base = env->GetDirectBufferAddress(data);
    if (base == NULL) {
        return (jint) k_EResultInvalidParam;
    }
    SteamNetworkingIdentity identity = identityFromSteamID(steamID);
    EResult result = SteamNetworkingMessages()->SendMessageToUser(
        identity, (const void*) ((const uint8*) base + offset), (uint32) length,
        (int) sendFlags, (int) channel);
    return (jint) result;
}

JNIEXPORT jint JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingMessagesNative_receiveMessagesOnChannel(
    JNIEnv* env, jclass, jint channel, jobjectArray messages, jint maxMessages) {
    if (messages == NULL || maxMessages <= 0) {
        return 0;
    }
    std::vector<SteamNetworkingMessage_t*> received((size_t) maxMessages);
    int count = SteamNetworkingMessages()->ReceiveMessagesOnChannel(
        (int) channel, received.data(), (int) maxMessages);
    if (count <= 0) {
        return (jint) count;
    }

    jclass messageClass =
        env->FindClass("com/codedisaster/steamworks/SteamNetworkingMessage");
    jmethodID constructor = messageClass
        ? env->GetMethodID(messageClass, "<init>", "(JLjava/nio/ByteBuffer;IIJ)V")
        : NULL;
    if (constructor == NULL) {
        for (int i = 0; i < count; ++i) {
            received[i]->Release();
        }
        if (messageClass) env->DeleteLocalRef(messageClass);
        return 0;
    }

    for (int i = 0; i < count; ++i) {
        SteamNetworkingMessage_t* message = received[i];
        jlong peerSteamID = 0;
        if (message->m_identityPeer.m_eType == k_ESteamNetworkingIdentityType_SteamID) {
            peerSteamID = (jlong) message->m_identityPeer.GetSteamID64();
        }
        jobject buffer = env->NewDirectByteBuffer(message->m_pData, (jlong) message->m_cbSize);
        if (buffer == NULL) {
            message->Release();
            continue;
        }
        jobject object = env->NewObject(messageClass, constructor,
            (jlong) message, buffer, (jint) message->m_cbSize,
            (jint) message->m_nChannel, peerSteamID);
        if (object != NULL) {
            env->SetObjectArrayElement(messages, i, object);
            env->DeleteLocalRef(object);
        } else {
            message->Release();
        }
        env->DeleteLocalRef(buffer);
    }
    env->DeleteLocalRef(messageClass);
    return (jint) count;
}

JNIEXPORT void JNICALL
Java_com_codedisaster_steamworks_SteamNetworkingMessagesNative_releaseMessage(
    JNIEnv*, jclass, jlong message) {
    if (message != 0) {
        ((SteamNetworkingMessage_t*) message)->Release();
    }
}

}  // extern "C"

