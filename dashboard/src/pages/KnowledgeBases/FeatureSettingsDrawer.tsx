/**
 * Instance-wide knowledge feature settings: embedding model, OCR, rerank,
 * knowledge graph and the advanced-retrieval helper model.
 *
 * The drawer owns every draft value and the provider lists it needs; the page
 * only hands over the current capability and receives the updated one back
 * after a successful save.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import {
  Alert,
  App,
  Button,
  Drawer,
  Modal,
  Progress,
  Radio,
  Select,
  Spin,
  Switch,
  Typography,
} from "antd";
import { Download } from "lucide-react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import cx from "classnames";

import {
  knowledgeBasesApi,
  type KnowledgeCapability,
  type KnowledgeGraphOptions,
  type KnowledgeOnnxModel,
  type KnowledgeRerankOptions,
} from "../../api/modules/knowledgeBases";
import { apiErrorMessage } from "../../utils/apiError";
import { formatSizeGb } from "../../utils/embeddingDownload";
import { useIsMobile } from "../../hooks/useIsMobile";
import styles from "./index.module.less";

type ProviderOption = {
  provider_id: string;
  provider_name: string;
  models: { id: string; name: string }[];
};

export default function FeatureSettingsDrawer({
  open,
  capability,
  onClose,
  onCapabilityChange,
}: {
  open: boolean;
  capability: KnowledgeCapability | null;
  onClose: () => void;
  onCapabilityChange: (next: KnowledgeCapability) => void;
}) {
  const { t } = useTranslation();
  const { modal, message } = App.useApp();
  const navigate = useNavigate();
  const isMobile = useIsMobile();

  // Draft values: edited here, only committed on save.
  const [enabled, setEnabled] = useState(false);
  const [saving, setSaving] = useState(false);
  const [model, setModel] = useState<string>();
  const [backend, setBackend] = useState<"onnx" | "remote">("remote");
  const [providerId, setProviderId] = useState<string>();
  const [optionsLoading, setOptionsLoading] = useState(false);

  const [ocrEnabled, setOcrEnabled] = useState(false);
  const [ocrBackend, setOcrBackend] = useState<"onnx" | "remote">("remote");
  const [ocrModel, setOcrModel] = useState<string>();
  const [ocrProviderId, setOcrProviderId] = useState<string>();
  const [ocrProviders, setOcrProviders] = useState<ProviderOption[]>([]);

  const [rerankEnabled, setRerankEnabled] = useState(false);
  const [rerankProviderId, setRerankProviderId] = useState<string>();
  const [rerankModel, setRerankModel] = useState<string>();
  const [rerankProviders, setRerankProviders] = useState<
    KnowledgeRerankOptions["providers"]
  >([]);

  const [graphEnabled, setGraphEnabled] = useState(false);
  const [graphProviderId, setGraphProviderId] = useState<string>();
  const [graphModel, setGraphModel] = useState<string>();
  const [graphProviders, setGraphProviders] = useState<
    KnowledgeGraphOptions["remote"]
  >([]);

  const [pageindexProviderId, setPageindexProviderId] = useState<string>();
  const [pageindexModel, setPageindexModel] = useState<string>();

  const [catalog, setCatalog] = useState<KnowledgeOnnxModel[]>([]);
  const [remoteProviders, setRemoteProviders] = useState<ProviderOption[]>([]);
  const [onnxExpanded, setOnnxExpanded] = useState(false);
  const [onnxExpanding, setOnnxExpanding] = useState(false);
  const onnxExpandedRef = useRef(false);

  const [downloading, setDownloading] = useState(false);
  const [progressOpen, setProgressOpen] = useState(false);
  const [progress, setProgress] = useState(0);
  const [progressLabel, setProgressLabel] = useState("");
  const [progressModel, setProgressModel] = useState("");
  const downloadTimer = useRef<ReturnType<typeof setInterval> | null>(null);

  const loadEmbeddingOptions = useCallback(
    async (allOnnx = false) => {
      if (allOnnx) {
        setOnnxExpanding(true);
      } else {
        setOptionsLoading(true);
      }
      try {
        const options = await knowledgeBasesApi.getEmbeddingOptions({ allOnnx });
        setCatalog(options.onnx);
        setRemoteProviders(options.remote);
        if (allOnnx) {
          onnxExpandedRef.current = true;
          setOnnxExpanded(true);
        }
        return options;
      } catch (error) {
        message.error(
          apiErrorMessage(error, t("knowledgeBases.loadFailed"), t),
        );
        return undefined;
      } finally {
        setOptionsLoading(false);
        setOnnxExpanding(false);
      }
    },
    [message, t],
  );

  const stopDownloadWatch = useCallback(() => {
    if (downloadTimer.current) {
      clearInterval(downloadTimer.current);
      downloadTimer.current = null;
    }
  }, []);

  const applyDownloadProgress = useCallback(
    (modelId: string, status: string, rawProgress: number) => {
      const pct = Math.max(
        0,
        Math.min(100, Math.round((rawProgress || 0) * 100)),
      );
      setProgress(pct);
      if (status === "loading") {
        setProgressLabel(t("models.onnxDownloadLoading", { model: modelId }));
      } else if (status === "downloading") {
        setProgressLabel(t("models.onnxDownloading", { model: modelId }));
      } else {
        setProgressLabel(t("models.localDownloadPreparing"));
      }
    },
    [t],
  );

  const finishDownload = useCallback(
    async (modelId: string, status: string, error?: string | null) => {
      stopDownloadWatch();
      setDownloading(false);
      setProgressOpen(false);
      await loadEmbeddingOptions(onnxExpandedRef.current);
      if (status === "done") {
        try {
          await knowledgeBasesApi.activateOnnx(modelId);
          message.success(t("knowledgeBases.onnxServiceEnabled"));
        } catch (activateError) {
          message.success(t("models.onnxDownloadDone", { model: modelId }));
          message.warning(
            apiErrorMessage(
              activateError,
              t("knowledgeBases.featureSaveFailed"),
              t,
            ),
          );
        }
        return;
      }
      message.error(error || t("models.onnxDownloadFailed"));
    },
    [loadEmbeddingOptions, message, stopDownloadWatch, t],
  );

  const watchDownloadStatus = useCallback(
    (modelId: string) => {
      stopDownloadWatch();
      let inFlight = false;
      let stopped = false;
      const tick = async () => {
        if (inFlight || stopped) return;
        inFlight = true;
        try {
          const state = await knowledgeBasesApi.getOnnxDownloadStatus();
          applyDownloadProgress(
            state.model_name || modelId,
            state.status,
            state.progress,
          );
          if (state.status === "done" || state.status === "failed") {
            stopped = true;
            stopDownloadWatch();
            await finishDownload(
              state.model_name || modelId,
              state.status,
              state.error,
            );
          }
        } catch (error) {
          stopped = true;
          stopDownloadWatch();
          await finishDownload(
            modelId,
            "failed",
            error instanceof Error ? error.message : String(error),
          );
        } finally {
          inFlight = false;
        }
      };
      downloadTimer.current = setInterval(() => {
        void tick();
      }, 500);
      void tick();
    },
    [applyDownloadProgress, finishDownload, stopDownloadWatch],
  );

  useEffect(() => () => stopDownloadWatch(), [stopDownloadWatch]);

  // Seed the drafts from the current capability whenever the drawer opens.
  useEffect(() => {
    if (!open) return;
    const selectedModel = capability?.selected_model || undefined;
    const selectedBackend = capability?.backend ?? "onnx";
    onnxExpandedRef.current = false;
    setOnnxExpanded(false);
    setEnabled(Boolean(capability?.feature_enabled));
    setBackend(selectedBackend);
    setModel(selectedModel);
    setProviderId(capability?.provider_id || undefined);
    setOcrEnabled(Boolean(capability?.ocr?.enabled));
    setOcrBackend(capability?.ocr?.backend ?? "onnx");
    setOcrModel(capability?.ocr?.model || "rapidocr");
    setOcrProviderId(capability?.ocr?.provider_id || undefined);
    setRerankEnabled(Boolean(capability?.rerank?.enabled));
    setRerankProviderId(capability?.rerank?.provider_id || undefined);
    setRerankModel(capability?.rerank?.model || undefined);
    setGraphEnabled(Boolean(capability?.graph?.enabled));
    setGraphProviderId(capability?.graph?.provider_id || undefined);
    setGraphModel(capability?.graph?.model || undefined);
    setPageindexProviderId(capability?.pageindex_llm?.provider_id || undefined);
    setPageindexModel(capability?.pageindex_llm?.model || undefined);

    void (async () => {
      const options = await loadEmbeddingOptions(false);
      const selectedInCatalog = Boolean(
        selectedModel && options?.onnx.some((model) => model.id === selectedModel),
      );
      if (selectedBackend === "onnx" && selectedModel && !selectedInCatalog) {
        await loadEmbeddingOptions(true);
      }
    })();
    void knowledgeBasesApi.getOcrOptions().then(
      (options) => setOcrProviders(options.remote),
      () => undefined,
    );
    void knowledgeBasesApi.getRerankOptions().then(
      (options) => setRerankProviders(options.providers),
      () => undefined,
    );
    void knowledgeBasesApi.getGraphOptions().then(
      (options) => setGraphProviders(options.remote),
      () => undefined,
    );
    void knowledgeBasesApi.getOnnxDownloadStatus().then((state) => {
      if (state.status === "downloading" || state.status === "loading") {
        const modelId = state.model_name;
        setDownloading(true);
        setProgressModel(modelId);
        setProgressOpen(true);
        applyDownloadProgress(modelId, state.status, state.progress);
        watchDownloadStatus(modelId);
      }
    });
  }, [
    applyDownloadProgress,
    capability,
    loadEmbeddingOptions,
    open,
    watchDownloadStatus,
  ]);

  const save = async (confirmed = false) => {
    if (!enabled) {
      setSaving(true);
      try {
        onCapabilityChange(await knowledgeBasesApi.setFeature({ enabled: false }));
        onClose();
        message.success(t("knowledgeBases.featureDisabled"));
      } catch (error) {
        message.error(
          apiErrorMessage(error, t("knowledgeBases.featureSaveFailed"), t),
        );
      } finally {
        setSaving(false);
      }
      return;
    }
    if (!model || (backend === "remote" && !providerId)) return;
    if (ocrEnabled && ocrBackend === "remote" && (!ocrProviderId || !ocrModel)) {
      return;
    }
    if (rerankEnabled && (!rerankProviderId || !rerankModel)) return;
    if (graphEnabled && (!graphProviderId || !graphModel)) return;
    if (pageindexProviderId && !pageindexModel) return;
    if (
      backend === "onnx" &&
      !catalog.find((entry) => entry.id === model)?.downloaded
    ) {
      message.warning(t("knowledgeBases.downloadNeedModel"));
      return;
    }
    if (
      !confirmed &&
      capability?.feature_enabled &&
      (capability.backend !== backend ||
        capability.selected_model !== model ||
        capability.provider_id !==
          (backend === "remote" ? providerId : "") ||
        capability.ocr?.enabled !== ocrEnabled ||
        capability.ocr?.backend !== ocrBackend ||
        (ocrEnabled &&
          ocrBackend === "remote" &&
          (capability.ocr?.model !== ocrModel ||
            capability.ocr?.provider_id !== ocrProviderId)))
    ) {
      modal.confirm({
        title: t("knowledgeBases.rebuildConfirmTitle"),
        content: t("knowledgeBases.rebuildConfirmDescription"),
        okText: t("common.confirm"),
        cancelText: t("common.cancel"),
        onOk: () => void save(true),
      });
      return;
    }
    setSaving(true);
    try {
      const next = await knowledgeBasesApi.setFeature({
        enabled: true,
        backend,
        model,
        provider_id: backend === "remote" ? providerId : "",
        ocr_enabled: ocrEnabled,
        ocr_backend: ocrBackend,
        ocr_model: ocrBackend === "remote" ? ocrModel : "rapidocr",
        ocr_provider_id: ocrBackend === "remote" ? ocrProviderId : "",
        rerank_enabled: rerankEnabled,
        rerank_provider_id: rerankProviderId ?? "",
        rerank_model: rerankModel ?? "",
        graph_enabled: graphEnabled,
        graph_provider_id: graphProviderId ?? "",
        graph_model: graphModel ?? "",
        pageindex_llm_provider_id: pageindexProviderId ?? "",
        pageindex_llm_model: pageindexModel ?? "",
      });
      onCapabilityChange(next);
      onClose();
      message.success(t("knowledgeBases.featureEnabled"));
    } catch (error) {
      message.error(
        apiErrorMessage(error, t("knowledgeBases.featureSaveFailed"), t),
      );
    } finally {
      setSaving(false);
    }
  };

  const startDownload = async (modelId: string) => {
    const entry = catalog.find((item) => item.id === modelId);
    const size = formatSizeGb(entry?.size_gb);
    modal.confirm({
      title: t("models.localDownloadConfirmTitle"),
      content: t("models.localDownloadConfirmOnnx", {
        name: modelId,
        size: size || t("knowledgeBases.sizeUnknown"),
      }),
      okText: t("knowledgeBases.downloadModel"),
      cancelText: t("common.cancel"),
      // Return void so antd closes this confirm immediately. An async onOk
      // stays open (OK button loading) until the download settles, and
      // modal.confirm is pinned at z-index 2000, above the progress dialog.
      onOk: () => {
        setDownloading(true);
        setProgressModel(modelId);
        setProgress(0);
        setProgressLabel(t("models.localDownloadPreparing"));
        setProgressOpen(true);
        void knowledgeBasesApi.downloadOnnx(modelId).then(
          () => {
            watchDownloadStatus(modelId);
          },
          (error: unknown) => {
            setDownloading(false);
            setProgressOpen(false);
            message.error(
              apiErrorMessage(error, t("models.onnxDownloadFailed"), t),
            );
          },
        );
      },
    });
  };

  const dismissProgress = () => {
    setProgressOpen(false);
    message.info(t("models.localDownloadBackground"));
  };

  const selectedRemoteModels =
    remoteProviders.find((provider) => provider.provider_id === providerId)
      ?.models ?? [];

  return (
    <>
      <Drawer
        title={t("knowledgeBases.settingsTitle")}
        placement="right"
        width={isMobile ? "100%" : 520}
        // Below antd's default dialog layer (1000) so confirm/progress modals
        // opened from inside this drawer always stack above it.
        zIndex={990}
        open={open}
        onClose={onClose}
        destroyOnHidden
        footer={
          <div className={styles.drawerFooter}>
            <Button onClick={onClose}>{t("common.cancel")}</Button>
            <Button
              type="primary"
              loading={saving}
              disabled={
                enabled
                  ? !model ||
                    (backend === "remote" && !providerId) ||
                    (ocrEnabled &&
                      ocrBackend === "remote" &&
                      (!ocrProviderId || !ocrModel)) ||
                    (rerankEnabled && (!rerankProviderId || !rerankModel)) ||
                    (backend === "onnx" &&
                      !catalog.find((entry) => entry.id === model)?.downloaded) ||
                    optionsLoading ||
                    downloading
                  : false
              }
              onClick={() => void save()}
            >
              {t("common.save")}
            </Button>
          </div>
        }
      >
        <div className={styles.formOptions}>
          <div className={styles.formOptionRow}>
            <div className={styles.formOptionCopy}>
              <span className={styles.switchLabel}>
                {t("knowledgeBases.settingsOpen")}
              </span>
              <span className={styles.formOptionHint}>
                {t("knowledgeBases.settingsLead")}
              </span>
            </div>
            <Switch size="small" checked={enabled} onChange={setEnabled} />
          </div>
        </div>

        {enabled ? (
          <Spin spinning={optionsLoading}>
            <div className={styles.settingsBody}>
              <div className={styles.settingsFieldLabel}>
                {t("knowledgeBases.selectModel")}
              </div>
              <Radio.Group
                className={styles.featureBackend}
                value={backend}
                onChange={(event) => {
                  setBackend(event.target.value);
                  setModel(undefined);
                }}
              >
                <Radio value="remote">
                  {t("knowledgeBases.remoteEmbedding")}
                </Radio>
              </Radio.Group>
              {backend === "remote" ? (
                <div className={styles.featureFields}>
                  <Select
                    value={providerId}
                    onChange={(id) => {
                      setProviderId(id);
                      setModel(undefined);
                    }}
                    placeholder={t("knowledgeBases.selectProvider")}
                    options={remoteProviders.map((provider) => ({
                      value: provider.provider_id,
                      label: provider.provider_name,
                    }))}
                    notFoundContent={t("knowledgeBases.noProviders")}
                  />
                  <div className={styles.onnxModelList}>
                    {selectedRemoteModels.map((entry) => {
                      const selected = model === entry.id;
                      return (
                        <button
                          key={entry.id}
                          type="button"
                          className={cx(
                            styles.onnxModelItem,
                            selected && styles.onnxModelItemActive,
                          )}
                          onClick={() => setModel(entry.id)}
                        >
                          <span className={styles.onnxModelName}>
                            {entry.name}
                          </span>
                        </button>
                      );
                    })}
                    {providerId && selectedRemoteModels.length === 0 ? (
                      <span className={styles.settingsHint}>
                        {t("knowledgeBases.noModels")}
                      </span>
                    ) : null}
                  </div>
                </div>
              ) : (
                <div className={styles.onnxModelList}>
                  {catalog.map((entry) => {
                    const selected = model === entry.id;
                    const size = formatSizeGb(entry.size_gb);
                    const inFlight = downloading && progressModel === entry.id;
                    return (
                      <div
                        key={entry.id}
                        className={cx(
                          styles.onnxModelItem,
                          selected && styles.onnxModelItemActive,
                        )}
                        onClick={() => setModel(entry.id)}
                        onKeyDown={(event) => {
                          if (event.key === "Enter" || event.key === " ") {
                            event.preventDefault();
                            setModel(entry.id);
                          }
                        }}
                        role="button"
                        tabIndex={0}
                      >
                        <div className={styles.onnxModelInfo}>
                          <span className={styles.onnxModelName}>
                            {entry.name}
                          </span>
                          <span className={styles.onnxModelMeta}>
                            {entry.recommended
                              ? t("knowledgeBases.recommended")
                              : null}
                            {entry.recommended ? " · " : null}
                            {size
                              ? t("knowledgeBases.approxSize", { size })
                              : t("knowledgeBases.sizeUnknown")}
                            {entry.downloaded
                              ? null
                              : ` · ${t("knowledgeBases.notDownloaded")}`}
                          </span>
                        </div>
                        {entry.downloaded ? null : (
                          <Button
                            size="small"
                            icon={<Download size={14} />}
                            loading={inFlight}
                            disabled={downloading && !inFlight}
                            onClick={(event) => {
                              event.stopPropagation();
                              setModel(entry.id);
                              void startDownload(entry.id);
                            }}
                          >
                            {t("knowledgeBases.downloadModel")}
                          </Button>
                        )}
                      </div>
                    );
                  })}
                  {catalog.length === 0 ? (
                    <span className={styles.settingsHint}>
                      {t("knowledgeBases.noModels")}
                    </span>
                  ) : null}
                  {catalog.length > 0 && !onnxExpanded ? (
                    <Button
                      type="link"
                      loading={onnxExpanding}
                      className={styles.showMoreOnnx}
                      onClick={() => void loadEmbeddingOptions(true)}
                    >
                      {t("knowledgeBases.showMoreOnnx")}
                    </Button>
                  ) : null}
                </div>
              )}
              <span className={styles.settingsHint}>
                {t("knowledgeBases.enableDescription")}
              </span>
              <Typography.Link onClick={() => navigate("/admin/models")}>
                {t("knowledgeBases.manageModels")}
              </Typography.Link>
              <div className={styles.ocrSettings}>
                <div className={styles.formOptions}>
                  <div className={styles.formOptionRow}>
                    <div className={styles.formOptionCopy}>
                      <span className={styles.switchLabel}>
                        {t("knowledgeBases.ocrTitle")}
                      </span>
                      <span className={styles.formOptionHint}>
                        {t("knowledgeBases.ocrDescription")}
                      </span>
                    </div>
                    <Switch size="small" checked={ocrEnabled} onChange={setOcrEnabled} />
                  </div>
                </div>
                {ocrEnabled ? (
                  <div className={styles.featureFields}>
                    <Radio.Group
                      className={styles.featureBackend}
                      value={ocrBackend}
                      onChange={(event) => {
                        const next = event.target.value as "onnx" | "remote";
                        setOcrBackend(next);
                        setOcrModel(next === "onnx" ? "rapidocr" : undefined);
                        setOcrProviderId(undefined);
                      }}
                    >
                      <Radio value="remote">
                        {t("knowledgeBases.ocrRemote")}
                      </Radio>
                    </Radio.Group>
                    {ocrBackend === "onnx" ? (
                      <div
                        className={cx(
                          styles.onnxModelItem,
                          styles.onnxModelItemActive,
                        )}
                      >
                        <div className={styles.onnxModelInfo}>
                          <span className={styles.onnxModelName}>
                            RapidOCR (ONNX)
                          </span>
                          <span className={styles.onnxModelMeta}>
                            {t("knowledgeBases.ocrLocalHint")}
                          </span>
                        </div>
                      </div>
                    ) : (
                      <>
                        <Alert
                          type="warning"
                          showIcon
                          message={t("knowledgeBases.ocrRemotePrivacy")}
                        />
                        <Select
                          value={ocrProviderId}
                          onChange={(id) => {
                            setOcrProviderId(id);
                            setOcrModel(undefined);
                          }}
                          placeholder={t("knowledgeBases.selectProvider")}
                          options={ocrProviders.map((provider) => ({
                            value: provider.provider_id,
                            label: provider.provider_name,
                          }))}
                          notFoundContent={t("knowledgeBases.ocrNoProviders")}
                        />
                        <Select
                          value={ocrModel}
                          onChange={setOcrModel}
                          placeholder={t("knowledgeBases.ocrSelectModel")}
                          options={(
                            ocrProviders.find(
                              (provider) => provider.provider_id === ocrProviderId,
                            )?.models ?? []
                          ).map((entry) => ({
                            value: entry.id,
                            label: entry.name,
                          }))}
                          disabled={!ocrProviderId}
                          notFoundContent={t("knowledgeBases.ocrNoModels")}
                        />
                      </>
                    )}
                  </div>
                ) : null}
              </div>
              <div className={styles.ocrSettings}>
                <div className={styles.formOptions}>
                  <div className={styles.formOptionRow}>
                    <div className={styles.formOptionCopy}>
                      <span className={styles.switchLabel}>
                        {t("knowledgeBases.rerankTitle")}
                      </span>
                      <span className={styles.formOptionHint}>
                        {t("knowledgeBases.rerankDescription")}
                      </span>
                    </div>
                    <Switch
                      size="small"
                      checked={rerankEnabled}
                      onChange={setRerankEnabled}
                    />
                  </div>
                </div>
                {rerankEnabled ? (
                  <div className={styles.featureFields}>
                    <Select
                      value={rerankProviderId}
                      onChange={(id) => {
                        setRerankProviderId(id);
                        setRerankModel(undefined);
                      }}
                      placeholder={t("knowledgeBases.selectProvider")}
                      options={rerankProviders.map((provider) => ({
                        value: provider.provider_id,
                        label: provider.provider_name,
                      }))}
                      notFoundContent={t("knowledgeBases.rerankNoProviders")}
                    />
                    <Select
                      value={rerankModel}
                      onChange={setRerankModel}
                      placeholder={t("knowledgeBases.rerankSelectModel")}
                      options={(
                        rerankProviders.find(
                          (provider) => provider.provider_id === rerankProviderId,
                        )?.models ?? []
                      ).map((entry) => ({
                        value: entry.id,
                        label: entry.name,
                      }))}
                      disabled={!rerankProviderId}
                    />
                    <span className={styles.formOptionHint}>
                      {t("knowledgeBases.rerankFallbackHint")}
                    </span>
                  </div>
                ) : null}
              </div>
              <div className={styles.ocrSettings}>
                <div className={styles.formOptions}>
                  <div className={styles.formOptionRow}>
                    <div className={styles.formOptionCopy}>
                      <span className={styles.switchLabel}>
                        {t("knowledgeBases.graphSettingsTitle")}
                      </span>
                      <span className={styles.formOptionHint}>
                        {t("knowledgeBases.graphSettingsDescription")}
                      </span>
                    </div>
                    <Switch
                      size="small"
                      checked={graphEnabled}
                      onChange={setGraphEnabled}
                    />
                  </div>
                </div>
                {graphEnabled ? (
                  <div className={styles.featureFields}>
                    <div className={styles.settingsFieldLabel}>
                      {t("knowledgeBases.graphModelLabel")}
                    </div>
                    <Select
                      value={graphProviderId}
                      onChange={(id) => {
                        setGraphProviderId(id);
                        setGraphModel(undefined);
                      }}
                      placeholder={t("knowledgeBases.selectProvider")}
                      options={graphProviders.map((provider) => ({
                        value: provider.provider_id,
                        label: provider.provider_name,
                      }))}
                      notFoundContent={t("knowledgeBases.graphNoProviders")}
                    />
                    <div className={styles.onnxModelList}>
                      {(
                        graphProviders.find(
                          (provider) => provider.provider_id === graphProviderId,
                        )?.models ?? []
                      ).map((entry) => (
                        <button
                          key={entry.id}
                          type="button"
                          className={cx(
                            styles.onnxModelItem,
                            graphModel === entry.id &&
                              styles.onnxModelItemActive,
                          )}
                          aria-pressed={graphModel === entry.id}
                          onClick={() => setGraphModel(entry.id)}
                        >
                          <span className={styles.onnxModelName}>
                            {entry.name}
                          </span>
                        </button>
                      ))}
                      {graphProviderId &&
                      (graphProviders.find(
                        (provider) => provider.provider_id === graphProviderId,
                      )?.models.length ?? 0) === 0 ? (
                        <span className={styles.settingsHint}>
                          {t("knowledgeBases.graphNoModels")}
                        </span>
                      ) : null}
                    </div>
                    <Alert
                      type="warning"
                      showIcon
                      message={t("knowledgeBases.graphSettingsPrivacy")}
                    />
                  </div>
                ) : null}
              </div>
              <div className={styles.ocrSettings}>
                <div className={styles.formOptions}>
                  <div className={styles.formOptionRow}>
                    <div className={styles.formOptionCopy}>
                      <span className={styles.switchLabel}>
                        {t("knowledgeBases.advancedRetrievalTitle")}
                      </span>
                      <span className={styles.formOptionHint}>
                        {t("knowledgeBases.advancedRetrievalDescription")}
                      </span>
                    </div>
                  </div>
                </div>
                <div className={styles.featureFields}>
                  <div className={styles.settingsFieldLabel}>
                    {t("knowledgeBases.advancedRetrievalModelLabel")}
                  </div>
                  <Select
                    value={pageindexProviderId}
                    onChange={(id) => {
                      setPageindexProviderId(id);
                      setPageindexModel(undefined);
                    }}
                    placeholder={t("knowledgeBases.selectProvider")}
                    options={graphProviders.map((provider) => ({
                      value: provider.provider_id,
                      label: provider.provider_name,
                    }))}
                    notFoundContent={t("knowledgeBases.graphNoProviders")}
                    allowClear
                  />
                  <div className={styles.onnxModelList}>
                    {(
                      graphProviders.find(
                        (provider) => provider.provider_id === pageindexProviderId,
                      )?.models ?? []
                    ).map((entry) => (
                      <button
                        key={entry.id}
                        type="button"
                        className={cx(
                          styles.onnxModelItem,
                          pageindexModel === entry.id &&
                            styles.onnxModelItemActive,
                        )}
                        aria-pressed={pageindexModel === entry.id}
                        onClick={() => setPageindexModel(entry.id)}
                      >
                        <span className={styles.onnxModelName}>
                          {entry.name}
                        </span>
                      </button>
                    ))}
                  </div>
                  <span className={styles.formOptionHint}>
                    {t("knowledgeBases.advancedRetrievalFallbackHint")}
                  </span>
                </div>
              </div>
            </div>
          </Spin>
        ) : null}
      </Drawer>
      <Modal
        open={progressOpen}
        title={t("models.localDownloadProgressTitle")}
        onCancel={dismissProgress}
        closable
        maskClosable
        destroyOnHidden={false}
        // Above modal.confirm (zIndexPopupBase + CONTAINER_MAX_OFFSET = 2000)
        // so this dialog is not covered while the confirm is closing.
        zIndex={2100}
        footer={
          <Button onClick={dismissProgress}>
            {t("models.localDownloadContinueBackground")}
          </Button>
        }
      >
        <div className={styles.downloadProgressLabel}>
          {progressLabel || progressModel}
        </div>
        <Progress percent={progress} status="active" />
        <span className={styles.settingsHint}>
          {t("models.localDownloadBackgroundHint")}
        </span>
      </Modal>
    </>
  );
}
