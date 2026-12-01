package ae.numbers.app;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.text.NumberFormat;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.regex.Pattern;

/**
 * Background check for saved alerts: every few hours it downloads the public number list and
 * posts a notification for each alert that has numbers it has not reported before.
 */
public class AlertJob extends JobService {
    static final String DATA_URL = "https://raw.githubusercontent.com/UAEmirates/uae-numbers-app/main/data/numbers.json";
    static final String EXTRA_SEARCH = "alert_search";
    private static final int JOB_ID = 42;
    private static final String PREFS = "alerts";
    private static final String CHANNEL = "alerts";

    /** Rules come from the page as [{id, q, re, max, label, seed:[keys]}]. New rules start with their seed as already seen. */
    static void saveRules(Context ctx, String rulesJson) {
        try {
            SharedPreferences p = ctx.getSharedPreferences(PREFS, MODE_PRIVATE);
            JSONArray rules = new JSONArray(rulesJson);
            SharedPreferences.Editor e = p.edit();
            Set<String> ids = new HashSet<>();
            for (int i = 0; i < rules.length(); i++) {
                JSONObject r = rules.getJSONObject(i);
                String id = r.getString("id");
                ids.add(id);
                if (!p.contains("seen_" + id)) {
                    Set<String> seen = new HashSet<>();
                    JSONArray seed = r.optJSONArray("seed");
                    if (seed != null) for (int j = 0; j < seed.length(); j++) seen.add(seed.getString(j));
                    e.putStringSet("seen_" + id, seen);
                }
                r.remove("seed");
            }
            for (String k : p.getAll().keySet()) {
                if (k.startsWith("seen_") && !ids.contains(k.substring(5))) e.remove(k);
            }
            e.putString("rules", rules.toString());
            e.apply();
            JobScheduler js = (JobScheduler) ctx.getSystemService(Context.JOB_SCHEDULER_SERVICE);
            if (rules.length() == 0) {
                js.cancel(JOB_ID);
            } else if (js.getPendingJob(JOB_ID) == null) {
                js.schedule(new JobInfo.Builder(JOB_ID, new ComponentName(ctx, AlertJob.class))
                        .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                        .setPeriodic(3 * 60 * 60 * 1000L, 60 * 60 * 1000L)
                        .setPersisted(true)
                        .build());
            }
        } catch (Exception ignored) { }
    }

    @Override
    public boolean onStartJob(JobParameters params) {
        new Thread(() -> {
            try {
                check();
            } catch (Exception ignored) { }
            jobFinished(params, false);
        }).start();
        return true;
    }

    @Override
    public boolean onStopJob(JobParameters params) {
        return true;
    }

    private void check() throws Exception {
        SharedPreferences p = getSharedPreferences(PREFS, MODE_PRIVATE);
        JSONArray rules = new JSONArray(p.getString("rules", "[]"));
        if (rules.length() == 0) return;
        JSONObject data = new JSONObject(download());
        JSONArray rows = data.getJSONArray("rows");
        boolean ar = "ar".equals(p.getString("lang", Locale.getDefault().getLanguage()));
        NotificationManager nm = getSystemService(NotificationManager.class);
        nm.createNotificationChannel(new NotificationChannel(CHANNEL, ar ? "تنبيهات الأرقام" : "Number alerts", NotificationManager.IMPORTANCE_DEFAULT));
        NumberFormat nf = NumberFormat.getIntegerInstance(Locale.US);
        SharedPreferences.Editor e = p.edit();
        for (int i = 0; i < rules.length(); i++) {
            JSONObject r = rules.getJSONObject(i);
            String id = r.getString("id");
            Pattern re = r.optString("re", "").isEmpty() ? null : Pattern.compile(r.getString("re"));
            long max = r.optLong("max", 0);
            Set<String> seen = new HashSet<>(p.getStringSet("seen_" + id, new HashSet<>()));
            List<JSONObject> hits = new ArrayList<>();
            for (int j = 0; j < rows.length(); j++) {
                JSONObject row = rows.getJSONObject(j);
                if (!"Available".equals(row.optString("status"))) continue;
                boolean hasPrice = !row.isNull("price");
                if (max > 0 && (!hasPrice || row.optLong("price") > max)) continue;
                String digits = row.optString("number").replaceAll("[^0-9Xx]", "").toLowerCase(Locale.US);
                if (re != null && !re.matcher(digits).find()) continue;
                String key = row.optString("seller") + "|" + row.optString("number");
                if (seen.add(key)) hits.add(row);
            }
            if (hits.isEmpty()) continue;
            e.putStringSet("seen_" + id, seen);
            JSONObject first = hits.get(0);
            String price = first.isNull("price") ? (ar ? "السعر عند الطلب" : "Ask price") : nf.format(first.optLong("price")) + (ar ? " درهم" : " AED");
            String label = r.optString("label", r.optString("q", ""));
            String title = hits.size() == 1
                    ? (ar ? "رقم جديد: " : "New number: ") + first.optString("number")
                    : (ar ? hits.size() + " أرقام جديدة تطابق " : hits.size() + " new numbers match ") + label;
            String text = first.optString("number") + " · " + price + " · " + first.optString("seller");
            Intent open = new Intent(this, MainActivity.class).putExtra(EXTRA_SEARCH, r.optString("q", ""))
                    .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
            PendingIntent pi = PendingIntent.getActivity(this, id.hashCode(), open, PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
            Notification n = new Notification.Builder(this, CHANNEL)
                    .setSmallIcon(R.drawable.ic_notify)
                    .setContentTitle(title)
                    .setContentText(text)
                    .setStyle(new Notification.BigTextStyle().bigText(text))
                    .setContentIntent(pi)
                    .setAutoCancel(true)
                    .build();
            try {
                nm.notify(id.hashCode(), n);
            } catch (SecurityException ignored) { }
        }
        e.apply();
    }

    private static String download() throws Exception {
        HttpURLConnection c = (HttpURLConnection) new URL(DATA_URL + "?t=" + System.currentTimeMillis()).openConnection();
        c.setConnectTimeout(15000);
        c.setReadTimeout(30000);
        c.setUseCaches(false);
        try (InputStream in = c.getInputStream()) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buf = new byte[16384];
            int n;
            while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
            return out.toString(StandardCharsets.UTF_8.name());
        } finally {
            c.disconnect();
        }
    }
}
