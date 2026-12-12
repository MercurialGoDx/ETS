#if PLATFORM_MOBILE
using System;
using GoogleMobileAds.Api;
using GoogleMobileAds.Ump.Api;
using UnityEngine;

/// <summary>
/// Реклама Google AdMob: ролик за награду для продолжения после поражения и межстраничная
/// реклама после каждого второго забега.
///
/// Порядок старта по требованиям Google: сначала согласие (UMP, в ЕЭЗ и Великобритании
/// показывается форма), затем инициализация SDK и предзагрузка роликов. Без сети или без
/// согласия реклама просто не готова — игра идёт дальше без неё.
///
/// Идентификаторы ниже — тестовые идентификаторы Google. Перед релизом заменить их
/// (и App ID в Assets/GoogleMobileAds/Resources/GoogleMobileAdsSettings) на свои из AdMob.
/// </summary>
public static class AdsService
{
    // TODO(release): заменить на свои блоки из консоли AdMob.
    private const string RewardedUnitId = "ca-app-pub-3940256099942544/5224354917";
    private const string InterstitialUnitId = "ca-app-pub-3940256099942544/1033173712";

    private const int RunsPerInterstitial = 2;
    private const string FinishedRunsKey = "ads_finished_runs";
    private const float RetryDelaySeconds = 30f;

    private static bool initializationStarted;
    private static bool sdkReady;
    private static bool runEndedPending;
    private static RewardedAd rewarded;
    private static InterstitialAd interstitial;
    private static float nextRewardedRetry;
    private static float nextInterstitialRetry;

    public static bool IsRewardedReady => rewarded != null && rewarded.CanShowAd();

    public static void Initialize()
    {
        if (initializationStarted)
            return;
        initializationStarted = true;

        // Колбэки SDK иначе приходят с фонового потока, а мы трогаем из них Unity API.
        MobileAds.RaiseAdEventsOnUnityMainThread = true;

        var request = new ConsentRequestParameters();
        ConsentInformation.Update(request, updateError =>
        {
            if (updateError != null)
                Debug.LogWarning("[Ads] Не удалось обновить статус согласия: " + updateError.Message);

            ConsentForm.LoadAndShowConsentFormIfRequired(formError =>
            {
                if (formError != null)
                    Debug.LogWarning("[Ads] Форма согласия: " + formError.Message);
                StartSdkIfAllowed();
            });
        });

        // Согласие с прошлого запуска уже действует — не ждём ответа сервера.
        StartSdkIfAllowed();
    }

    private static void StartSdkIfAllowed()
    {
        if (sdkReady || !ConsentInformation.CanRequestAds())
            return;
        sdkReady = true;

        MobileAds.Initialize(_ =>
        {
            Debug.Log("[Ads] AdMob готов.");
            LoadRewarded();
            LoadInterstitial();
        });
    }

    /// <summary>Вызывать с главного потока каждый кадр-два: дозагружает ролики после сбоя.</summary>
    public static void Tick()
    {
        if (!sdkReady)
            return;
        if (rewarded == null && Time.unscaledTime >= nextRewardedRetry)
            LoadRewarded();
        if (interstitial == null && Time.unscaledTime >= nextInterstitialRetry)
            LoadInterstitial();
    }

    /// <summary>
    /// Показывает ролик за награду. onFinished(true) — игрок досмотрел и награда положена,
    /// false — ролика нет, он не открылся или закрыт раньше времени.
    /// </summary>
    public static void ShowRewarded(Action<bool> onFinished)
    {
        if (!IsRewardedReady)
        {
            onFinished?.Invoke(false);
            return;
        }

        RewardedAd ad = rewarded;
        rewarded = null;
        bool earned = false;
        bool finished = false;

        void Finish()
        {
            if (finished)
                return;
            finished = true;
            ad.Destroy();
            LoadRewarded();
            onFinished?.Invoke(earned);
        }

        ad.OnAdFullScreenContentClosed += Finish;
        ad.OnAdFullScreenContentFailed += error =>
        {
            Debug.LogWarning("[Ads] Ролик за награду не показался: " + error.GetMessage());
            Finish();
        };
        ad.Show(_ => earned = true);
    }

    /// <summary>Забег закончился поражением; учитывается при следующей загрузке сцены.</summary>
    public static void MarkRunEnded() => runEndedPending = true;

    /// <summary>Игрок продолжил забег за рекламу — поражение не считается концом забега.</summary>
    public static void CancelRunEnded() => runEndedPending = false;

    /// <summary>
    /// Вызывается после перезагрузки сцены (выход в меню или новый забег): каждый второй
    /// законченный забег показывает межстраничную рекламу.
    /// </summary>
    public static void OnSceneReloaded()
    {
        if (!runEndedPending)
            return;
        runEndedPending = false;

        int finished = PlayerPrefs.GetInt(FinishedRunsKey, 0) + 1;
        PlayerPrefs.SetInt(FinishedRunsKey, finished);
        PlayerPrefs.Save();

        if (finished % RunsPerInterstitial == 0)
            ShowInterstitial();
    }

    private static void ShowInterstitial()
    {
        if (interstitial == null || !interstitial.CanShowAd())
        {
            Debug.Log("[Ads] Межстраничная реклама не готова — пропускаем.");
            return;
        }

        InterstitialAd ad = interstitial;
        interstitial = null;
        ad.OnAdFullScreenContentClosed += () =>
        {
            ad.Destroy();
            LoadInterstitial();
        };
        ad.OnAdFullScreenContentFailed += error =>
        {
            Debug.LogWarning("[Ads] Межстраничная реклама не показалась: " + error.GetMessage());
            ad.Destroy();
            LoadInterstitial();
        };
        ad.Show();
        FirebaseServices.LogEvent("ad_interstitial");
    }

    private static void LoadRewarded()
    {
        nextRewardedRetry = Time.unscaledTime + RetryDelaySeconds;
        RewardedAd.Load(RewardedUnitId, new AdRequest(), (ad, error) =>
        {
            if (error != null || ad == null)
            {
                Debug.LogWarning("[Ads] Ролик за награду не загрузился: " + (error != null ? error.GetMessage() : "пусто"));
                return;
            }
            rewarded = ad;
        });
    }

    private static void LoadInterstitial()
    {
        nextInterstitialRetry = Time.unscaledTime + RetryDelaySeconds;
        InterstitialAd.Load(InterstitialUnitId, new AdRequest(), (ad, error) =>
        {
            if (error != null || ad == null)
            {
                Debug.LogWarning("[Ads] Межстраничная реклама не загрузилась: " + (error != null ? error.GetMessage() : "пусто"));
                return;
            }
            interstitial = ad;
        });
    }
}
#endif
