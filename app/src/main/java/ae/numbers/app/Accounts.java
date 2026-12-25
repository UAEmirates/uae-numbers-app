package ae.numbers.app;

import android.app.Activity;
import android.content.Context;
import android.content.SharedPreferences;
import android.os.CancellationSignal;

import androidx.credentials.ClearCredentialStateRequest;
import androidx.credentials.Credential;
import androidx.credentials.CredentialManager;
import androidx.credentials.CredentialManagerCallback;
import androidx.credentials.GetCredentialRequest;
import androidx.credentials.GetCredentialResponse;
import androidx.credentials.exceptions.ClearCredentialException;
import androidx.credentials.exceptions.GetCredentialCancellationException;
import androidx.credentials.exceptions.GetCredentialException;

import com.google.android.gms.tasks.Task;
import com.google.android.libraries.identity.googleid.GetSignInWithGoogleOption;
import com.google.android.libraries.identity.googleid.GoogleIdTokenCredential;
import com.google.firebase.FirebaseApp;
import com.google.firebase.FirebaseNetworkException;
import com.google.firebase.auth.AuthResult;
import com.google.firebase.auth.FirebaseAuth;
import com.google.firebase.auth.FirebaseAuthInvalidUserException;
import com.google.firebase.auth.FirebaseAuthUserCollisionException;
import com.google.firebase.auth.FirebaseAuthWebException;
import com.google.firebase.auth.FirebaseUser;
import com.google.firebase.auth.GoogleAuthProvider;
import com.google.firebase.auth.OAuthCredential;
import com.google.firebase.auth.OAuthProvider;

import org.json.JSONException;
import org.json.JSONObject;

import java.util.Arrays;

/**
 * Sign-in with Google or Apple through Firebase Auth. The page keeps favorites and settings in the person's own
 * Firestore document; this class only signs people in and out and hands the page a token.
 */
class Accounts {
    /** Receives the messages for window.__auth and window.__token, on the main thread. */
    interface Page {
        void auth(JSONObject message);

        void token(int id, String token);
    }

    private interface GoogleToken {
        void got(String idToken);
    }

    private final Activity activity;
    private final Page page;
    private final SharedPreferences prefs;
    private String appleAccessToken;

    Accounts(Activity activity, Page page) {
        this.activity = activity;
        this.page = page;
        prefs = activity.getSharedPreferences("account", Context.MODE_PRIVATE);
    }

    /** False until google-services.json is in the app; the page then hides everything about accounts. */
    boolean enabled() {
        return !FirebaseApp.getApps(activity).isEmpty() && webClientId() != null;
    }

    private String webClientId() {
        int id = activity.getResources().getIdentifier("default_web_client_id", "string", activity.getPackageName());
        return id == 0 ? null : activity.getString(id);
    }

    void state() {
        if (!enabled()) return;
        // Android may close the app while Apple's page is open in the browser; the result then waits here.
        Task<AuthResult> pending = FirebaseAuth.getInstance().getPendingAuthResult();
        if (pending != null) finishSignIn(pending, "apple");
        JSONObject user = userInfo();
        page.auth(json("init", true, "user", user == null ? JSONObject.NULL : user));
    }

    void signIn(String provider) {
        if (!enabled()) {
            fail(null);
        } else if ("apple".equals(provider)) {
            finishSignIn(FirebaseAuth.getInstance().startActivityForSignInWithProvider(activity, apple()), provider);
        } else {
            google(token -> finishSignIn(FirebaseAuth.getInstance().signInWithCredential(GoogleAuthProvider.getCredential(token, null)), provider));
        }
    }

    private void finishSignIn(Task<AuthResult> task, String provider) {
        task.addOnSuccessListener(r -> {
            prefs.edit().putString("provider", provider).apply();
            page.auth(json("user", userInfo()));
        }).addOnFailureListener(this::fail);
    }

    void signOut() {
        if (!enabled()) return;
        FirebaseAuth.getInstance().signOut();
        CredentialManager.create(activity).clearCredentialStateAsync(new ClearCredentialStateRequest(), new CancellationSignal(), activity.getMainExecutor(),
                new CredentialManagerCallback<Void, ClearCredentialException>() {
                    @Override
                    public void onResult(Void v) { }

                    @Override
                    public void onError(ClearCredentialException e) { }
                });
    }

    /** Deleting an account needs a fresh sign-in. For Apple it also gives the token used to revoke access. */
    void reauth() {
        FirebaseUser user = enabled() ? FirebaseAuth.getInstance().getCurrentUser() : null;
        if (user == null) {
            fail(null);
        } else if ("apple".equals(provider(user))) {
            user.startActivityForReauthenticateWithProvider(activity, apple()).addOnSuccessListener(r -> {
                appleAccessToken = r.getCredential() instanceof OAuthCredential ? ((OAuthCredential) r.getCredential()).getAccessToken() : null;
                page.auth(json("reauthed", true));
            }).addOnFailureListener(this::fail);
        } else {
            google(token -> user.reauthenticate(GoogleAuthProvider.getCredential(token, null))
                    .addOnSuccessListener(v -> page.auth(json("reauthed", true)))
                    .addOnFailureListener(this::fail));
        }
    }

    void deleteUser() {
        FirebaseUser user = enabled() ? FirebaseAuth.getInstance().getCurrentUser() : null;
        if (user == null) {
            fail(null);
            return;
        }
        String token = appleAccessToken;
        appleAccessToken = null;
        Runnable delete = () -> user.delete().addOnSuccessListener(v -> page.auth(json("deleted", true))).addOnFailureListener(this::fail);
        if (token == null) delete.run();
        else FirebaseAuth.getInstance().revokeAccessToken(token).addOnCompleteListener(t -> delete.run());
    }

    void token(int id) {
        FirebaseUser user = enabled() ? FirebaseAuth.getInstance().getCurrentUser() : null;
        if (user == null) {
            page.token(id, null);
            page.auth(json("user", JSONObject.NULL));
            return;
        }
        user.getIdToken(false).addOnSuccessListener(r -> page.token(id, r.getToken())).addOnFailureListener(e -> {
            page.token(id, null);
            // The account no longer exists, for example deleted from another device.
            if (e instanceof FirebaseAuthInvalidUserException) {
                signOut();
                page.auth(json("user", JSONObject.NULL));
            }
        });
    }

    private OAuthProvider apple() {
        return OAuthProvider.newBuilder("apple.com").setScopes(Arrays.asList("email", "name")).build();
    }

    private void google(GoogleToken next) {
        GetCredentialRequest request = new GetCredentialRequest.Builder()
                .addCredentialOption(new GetSignInWithGoogleOption.Builder(webClientId()).build()).build();
        CredentialManager.create(activity).getCredentialAsync(activity, request, new CancellationSignal(), activity.getMainExecutor(),
                new CredentialManagerCallback<GetCredentialResponse, GetCredentialException>() {
                    @Override
                    public void onResult(GetCredentialResponse response) {
                        Credential c = response.getCredential();
                        if (GoogleIdTokenCredential.TYPE_GOOGLE_ID_TOKEN_CREDENTIAL.equals(c.getType())) {
                            next.got(GoogleIdTokenCredential.createFrom(c.getData()).getIdToken());
                        } else {
                            fail(null);
                        }
                    }

                    @Override
                    public void onError(GetCredentialException e) {
                        fail(e);
                    }
                });
    }

    private void fail(Exception e) {
        String reason = "other";
        if (e instanceof GetCredentialCancellationException) reason = "cancel";
        else if (e instanceof FirebaseAuthWebException && "ERROR_WEB_CONTEXT_CANCELED".equals(((FirebaseAuthWebException) e).getErrorCode())) reason = "cancel";
        else if (e instanceof FirebaseNetworkException) reason = "net";
        else if (e instanceof FirebaseAuthUserCollisionException) reason = "exists";
        page.auth(json("error", reason));
    }

    private String provider(FirebaseUser user) {
        String saved = prefs.getString("provider", null);
        if (saved != null) return saved;
        return user.getProviderData().stream().anyMatch(p -> "apple.com".equals(p.getProviderId())) ? "apple" : "google";
    }

    private JSONObject userInfo() {
        FirebaseUser u = FirebaseAuth.getInstance().getCurrentUser();
        if (u == null) return null;
        return json("uid", u.getUid(), "provider", provider(u), "project", FirebaseApp.getInstance().getOptions().getProjectId(),
                "name", u.getDisplayName(), "email", u.getEmail());
    }

    /** Builds an object from key, value pairs; null values are left out. */
    private static JSONObject json(Object... pairs) {
        JSONObject o = new JSONObject();
        try {
            for (int i = 0; i < pairs.length; i += 2) o.putOpt((String) pairs[i], pairs[i + 1]);
        } catch (JSONException ignored) { }
        return o;
    }
}
