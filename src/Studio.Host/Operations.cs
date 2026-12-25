using System.Text.Json;
using Studio.Backend;
using Studio.Catalog;
using Studio.Gis;
using Studio.MintPy;
using Studio.Raster;
using Studio.Science;

namespace Studio.Host;

internal sealed record Empty;
internal sealed record Capabilities(int Version, bool EngineConfigured, bool Offline, string[] Methods);
internal sealed record CreateProject(Guid ProjectId, string Name, bool PreserveEmptyOnCancel = false);
internal sealed record ProjectKey(Guid ProjectId);
internal sealed record ProjectDetail(Project Project, JobRecord[] Jobs, UnreadableJob[] UnreadableJobs);
internal sealed record FileInput(string Path);
internal sealed record InspectRaster(string Path, string Dataset = "timeseries");
internal sealed record RasterRead(string Path, RasterWindow Window, string? SourceVersion = null);
internal sealed record VelocityWindowsRequest(VelocityInput Input, SourceFingerprint[] Sources, RasterWindow[] Windows);
internal sealed record LocatePoint(Guid ProjectId, Guid DatasetId, double Longitude, double Latitude);
internal sealed record Location(RasterCell? Cell);
internal sealed record Pixel(Guid ProjectId, Guid DatasetId, int Row, int Column);
internal sealed record WindowRequest(Guid ProjectId, Guid DatasetId, Period Period, RasterWindow Window,
    StudyReference? RelativeTo = null);
internal sealed record PreviewBatchRequest(Guid ProjectId, Guid DatasetId, Period Period, RasterWindow[] Windows,
    StudyReference? RelativeTo = null);
internal sealed record JobKey(Guid ProjectId, Guid JobId);
internal sealed record Product(Artifact Artifact, string Path);
internal sealed record Results(JobRecord Job, Product[] Products);
internal sealed record StackInput(CatalogQuery Query, CatalogScene Reference);
internal sealed record PlanInput(CatalogScene[] Scenes, PairCriteria Criteria);
internal sealed record InspectNisar(string[] Files);
internal sealed record CancelRequest(string RequestId);
internal sealed record Cancellation(bool Requested);
internal sealed record Operation(
    Type Input, Type Output, bool ReadsRaster, Func<Session, JsonElement, CancellationToken, Task<object>> Handle);

/// <summary>The host and the exported UI contract both enumerate these typed bindings.</summary>
internal static class Operations
{
    public const int Version = 1;
    public static readonly IReadOnlyDictionary<string, Operation> Methods = Register();

    private static Dictionary<string, Operation> Register()
    {
        var methods = new Dictionary<string, Operation>(StringComparer.Ordinal);
        void Async<T, U>(string name, Func<Session, T, CancellationToken, Task<U>> handler, bool reads = false)
            where T : class where U : notnull
        {
            methods.Add(name, new(typeof(T), typeof(U), reads, async (session, parameters, token) =>
            {
                var value = parameters.Deserialize<T>(StudioJson.ReadOptions)
                    ?? throw new JsonException("An object is required.");
                return await handler(session, value, token).ConfigureAwait(false);
            }));
        }
        void Sync<T, U>(string name, Func<Session, T, CancellationToken, U> handler, bool reads = false)
            where T : class where U : notnull =>
            Async<T, U>(name, (s, p, t) => Task.FromResult(handler(s, p, t)), reads);

        Sync<Empty, Capabilities>("system.describe", (s, _, _) =>
            new(Version, s.EngineConfigured, s.Offline, methods.Keys.Order(StringComparer.Ordinal).ToArray()));
        Sync<Empty, ResourceLimits>("system.limits", (s, _, _) => ResourceLimits.Read(s));
        Sync<LanguageChoice, GuideSettings>("settings.language", (s, p, _) => s.Workspace.GuideSettings(p));
        Sync<LanguageChoice, GuidePage>("help.guide", (s, p, _) =>
            Guides.Guide(p.Language ?? s.Workspace.GuideSettings(new()).Language));
        Sync<FindTopic, TaskMatch[]>("help.search", (s, p, _) =>
            Guides.Search(p.Query, p.Language ?? s.Workspace.GuideSettings(new()).Language, s.Offline, s.EngineConfigured));
        Async<Empty, SampleReading>("help.example", (_, _, t) => QuickStart.SampleAsync(t), reads: true);
        Async<CancelRequest, Cancellation>("request.cancel", async (s, p, _) =>
        {
            if (!s.Pending.TryGetValue(p.RequestId, out var active)) return new(false);
            return new(await active.CancelAsync().ConfigureAwait(false));
        });
        Sync<CreateProject, Project>("project.create", (s, p, _) => s.Workspace.Create(p.ProjectId, p.Name, p.PreserveEmptyOnCancel));
        Sync<ImportProject, Project>("project.import", (s, p, t) => s.Datasets.Import(p, t), reads: true);
        Sync<V11Inspect, V11Report>("project.inspectV11", (_, p, t) => Workspace.InspectV11(p, t), reads: true);
        Sync<V11Import, V11Imported>("project.importV11", (s, p, t) => s.Workspace.ImportV11(p, t), reads: true);
        Sync<RenameProject, Project>("project.rename", (s, p, _) => s.Workspace.Rename(p));
        Sync<CopyProject, Project>("project.copy", (s, p, t) => s.Workspace.Copy(p, t));
        Async<ProjectPackage, ProjectPackageInfo>("project.package", (s, p, t) =>
            s.Workspace.PackageAsync(s.Jobs, p, t), reads: true);
        Async<FileInput, ProjectPackageInfo>("project.inspectPackage", (s, p, t) =>
            s.Workspace.InspectPackageAsync(p.Path, t), reads: true);
        Async<UnpackProject, Project>("project.unpack", (s, p, t) =>
            s.Workspace.UnpackAsync(s.Jobs, p, t), reads: true);
        Sync<ProjectChange, ProjectSummary>("project.delete", (s, p, _) =>
            s.Jobs.WhileIdle(p.ProjectId, () => s.Workspace.Delete(p)));
        Sync<ProjectChange, Project>("project.restore", (s, p, _) => s.Workspace.Restore(p));
        Sync<Empty, RemovedItems>("project.removed", (s, _, t) => s.Workspace.Removed(t));
        Sync<ProjectKey, RecoveryCandidate>("project.recovery", (s, p, _) => s.Workspace.Recovery(p.ProjectId));
        Sync<RecoverProject, RecoveryResult>("project.recover", (s, p, t) =>
            s.Jobs.WhileIdle(p.ProjectId, () => s.Workspace.Recover(p, t)));
        Sync<DatasetChange, Project>("dataset.delete", (s, p, _) =>
            s.Jobs.WhileIdle(p.ProjectId, () => s.Workspace.DeleteDataset(p)));
        Sync<DatasetChange, Project>("dataset.restore", (s, p, _) => s.Workspace.RestoreDataset(p));
        Sync<ProjectKey, Dataset[]>("dataset.removed", (s, p, _) => s.Workspace.RemovedDatasets(p.ProjectId));
        Sync<RelinkDataset, Project>("dataset.relink", (s, p, t) => s.Datasets.Relink(p, t), reads: true);
        Sync<Empty, ProjectIndex>("project.list", (s, _, t) => s.Workspace.List(t));
        Sync<RecentQuery, RecentIndex>("project.recent", (s, p, t) => s.Jobs.Recent(p, t));
        Sync<ProjectKey, ProjectDetail>("project.open", (s, p, t) =>
        {
            var index = s.Jobs.List(p.ProjectId, t);
            return new(s.Workspace.OpenForUser(p.ProjectId, t), index.Jobs, index.UnreadableJobs);
        });
        Sync<InspectRaster, RasterInfo>("raster.inspect", (_, p, t) =>
            MintPyReader.Inspect(LocalPaths.Absolute(p.Path), p.Dataset, t, GeoRaster.CoordinateUnit), reads: true);
        static VelocityInput LocalVelocity(VelocityInput p) => p with
        {
            Path = LocalPaths.Absolute(p.Path),
            MaskPath = p.MaskPath is null ? null : LocalPaths.Absolute(p.MaskPath),
            CoherencePath = p.CoherencePath is null ? null : LocalPaths.Absolute(p.CoherencePath)
        };
        Sync<VelocityInput, VelocityReport>("raster.velocity", (_, p, t) =>
            VelocityReader.Read(LocalVelocity(p), t, GeoRaster.CoordinateUnit), reads: true);
        Sync<VelocityWindowsRequest, VelocityTile[]>("raster.velocityWindows", (_, p, t) =>
            VelocityReader.ReadWindows(LocalVelocity(p.Input), p.Sources, p.Windows, t, GeoRaster.CoordinateUnit), reads: true);
        Sync<FileInput, GeoRasterInfo>("geotiff.inspect", (_, p, t) =>
            GeoRaster.Inspect(LocalPaths.Absolute(p.Path), t), reads: true);
        Sync<ScalarBand, ScalarInfo>("raster.band", (_, p, t) => ScalarBands.Inspect(p, t), reads: true);
        Sync<BandSelection, ScalarTile>("raster.bandWindow", (_, p, t) => ScalarBands.Read(p, t), reads: true);
        Sync<StudyGrid, GridPage>("analysis.overview", (s, p, t) => s.Studies.Overview(p, t), reads: true);
        Sync<ReadingQuery, ReadingDetails>("analysis.reading", (s, p, t) => s.Studies.Reading(p, t), reads: true);
        Sync<SupportQuery, SupportComparison>("analysis.coverageChange", (s, p, t) => s.Studies.CompareSupport(p, t), reads: true);
        Sync<RateGrid, GridPage>("raster.velocityOverview", (_, p, t) => Studies.Overview(p, t), reads: true);
        Sync<BandGrid, GridPage>("raster.overview", (_, p, t) => Studies.Overview(p, t), reads: true);
        Async<WatchInput, WatchResult>("raster.watch", (s, p, t) => s.Studies.WatchAsync(p, s.Reader, t));
        Sync<RasterRead, GeoRasterTile>("geotiff.window", (_, p, t) =>
            GeoRaster.ReadWindow(LocalPaths.Absolute(p.Path), p.Window, t, p.SourceVersion), reads: true);
        Sync<LocatePoint, Location>("dataset.locate", (s, p, _) =>
            new(GeoRaster.Locate(s.Workspace.Find(p.ProjectId, p.DatasetId).Grid, p.Longitude, p.Latitude)));
        Sync<DatasetKey, Studio.Gis.GeoBounds>("dataset.bounds", (s, p, _) =>
            GeoRaster.Bounds(s.Workspace.Find(p.ProjectId, p.DatasetId).Grid));
        Sync<AttachDataset, Project>("dataset.attach", (s, p, t) => s.Datasets.Attach(p, t), reads: true);
        Sync<DatasetKey, Dataset>("dataset.verify", (s, p, t) => s.Datasets.Verify(p, t), reads: true);
        Sync<Pixel, PixelSeries>("dataset.sample", (s, p, t) =>
            s.Datasets.Sample(new(p.ProjectId, p.DatasetId), p.Row, p.Column, t), reads: true);
        Sync<ProfileRequest, PixelSeries[]>("dataset.profiles", (s, p, t) =>
            s.Datasets.Profiles(p, t), reads: true);
        Sync<StudyDraft, StudyPlan>("study.plan", (s, p, t) => s.Studies.Plan(p, t), reads: true);
        Async<StudyRun, JobRecord>("study.run", (s, p, _) => s.Studies.StartAsync(p));
        Async<StudyLookup, StudyReview>("study.review", (s, p, t) => s.Studies.ReviewAsync(p, t), reads: true);
        Async<StudyExport, JobRecord>("study.export", (s, p, _) => s.Studies.StartAsync(p));
        Async<StudyComparison, JobRecord>("study.compare", (s, p, _) => s.Studies.StartAsync(p));
        Async<FileInput, Artifact[]>("study.verify", (_, p, t) =>
            StudyArchive.VerifyAsync(LocalPaths.Absolute(p.Path), t), reads: true);
        Sync<WindowRequest, MapPreview>("analysis.preview", (s, p, t) =>
            s.Studies.Preview(new(p.ProjectId, p.DatasetId), p.Period, p.Window, t, p.RelativeTo), reads: true);
        Sync<PreviewBatchRequest, MapPreview[]>("analysis.previewBatch", (s, p, t) =>
            s.Studies.PreviewBatch(new(p.ProjectId, p.DatasetId), p.Period, p.Windows, t, p.RelativeTo), reads: true);
        Sync<PreviewBatchRequest, PreviewTile[]>("analysis.previewTiles", (s, p, t) =>
            s.Studies.PreviewTiles(new(p.ProjectId, p.DatasetId), p.Period, p.Windows, t, p.RelativeTo), reads: true);
        Async<MapRequest, JobRecord>("analysis.map", (s, p, _) => s.Studies.StartAsync(p));
        Async<RegionRequest, JobRecord>("analysis.regions", (s, p, _) => s.Studies.StartAsync(p));
        Async<PlateRequest, JobRecord>("analysis.plates", (s, p, _) => s.Studies.StartAsync(p));
        Async<SlopeRequest, JobRecord>("analysis.slope", (s, p, _) => s.Studies.StartAsync(p));
        Async<ProfileQuery, ProfileObservation>("slope.frame", (s, p, t) => s.Studies.FrameAsync(p, t));
        Async<ExportProfile, JobRecord>("slope.export", (s, p, _) => s.Studies.StartAsync(p));
        Async<CompareRequest, JobRecord>("analysis.compare", (s, p, _) => s.Studies.StartAsync(p));
        Async<DecomposeRequest, JobRecord>("analysis.decompose", (s, p, _) => s.Studies.StartAsync(p));
        Async<FusionRequest, JobRecord>("analysis.decomposeAligned", (s, p, _) => s.Studies.StartAsync(p));
        Sync<SurveyFile, SurveyInspection>("survey.inspect", (_, p, t) => Studies.InspectSurvey(p, t), reads: true);
        Async<SurveyTemplate, JobRecord>("survey.template", (s, p, _) => s.Studies.StartAsync(p));
        Async<SurveySave, JobRecord>("survey.save", (s, p, _) => s.Studies.StartAsync(p));
        Async<SurveyComparison, JobRecord>("survey.compare", (s, p, _) => s.Studies.StartAsync(p));

        Async<CatalogQuery, CatalogResult>("catalog.search", (s, p, t) => s.Catalog().SearchAsync(p, t));
        Async<StackInput, CatalogResult>("catalog.stack", (s, p, t) => s.Catalog().StackAsync(p.Query, p.Reference, t));
        Sync<PlanInput, PairPlan>("catalog.plan", (_, p, t) => PairPlanner.Plan(p.Scenes, p.Criteria, t));
        Sync<SaveCatalogArea, CatalogArea>("catalog.areaSave", (s, p, _) => s.Areas.Save(p));
        Sync<Empty, CatalogArea[]>("catalog.areaList", (s, _, _) => s.Areas.List());
        Sync<CatalogAreaKey, CatalogArea>("catalog.areaRemove", (s, p, _) => s.Areas.Remove(p));
        Async<CatalogAreaKey, CatalogResult>("catalog.searchSaved", (s, p, t) => s.Catalog().SearchAsync(s.Areas.Get(p).Query, t));
        Async<SbasRequest, SbasResult>("catalog.sbas", (s, p, t) => s.Stacks.ReadAsync(s.Catalog(), p, t));
        Async<CatalogAreaExport, JobRecord>("catalog.areaExport", (s, p, _) => new CatalogAreaExports(s.Areas, s.Jobs).ExportAsync(p));
        Async<CatalogDownload, JobRecord>("catalog.download", (s, p, t) => s.Orders.DownloadAsync(p, t));
        Async<AsterDownload, JobRecord>("terrain.download", (s, p, t) => s.Orders.DownloadAsync(p, t));
        Async<EarthdataLogin, Hyp3Account>("hyp3.connect", (s, p, t) => s.Orders.ConnectAsync(p, t));
        Async<Empty, bool>("hyp3.disconnect", (s, _, t) => s.Orders.DisconnectAsync(t));
        Async<Empty, Hyp3Account>("hyp3.account", (s, _, t) => s.Orders.AccountAsync(t));
        Async<Hyp3ReviewRequest, Hyp3Review>("hyp3.review", (s, p, t) => s.Orders.ReviewAsync(p, t));
        Async<Hyp3Approval, Hyp3Receipt>("hyp3.submit", (s, p, t) => s.Orders.SubmitAsync(p, t));
        Async<Empty, Hyp3Receipt[]>("hyp3.orders", (s, _, t) => s.Orders.ReceiptsAsync(t));
        Async<Hyp3History, Hyp3RemoteJob[]>("hyp3.history", (s, p, t) => s.Orders.HistoryAsync(p, t));
        Async<Hyp3JobKey, Hyp3RemoteJob>("hyp3.status", (s, p, t) => s.Orders.StatusAsync(p, t));
        Async<Hyp3Download, JobRecord>("hyp3.download", (s, p, t) => s.Orders.DownloadAsync(p, t));
        Sync<Empty, AgentDiscovery>("agent.discover", (_, _, _) => AgentShares.Discover());
        Async<AgentScope, AgentReview>("agent.review", (s, p, t) => s.Agents.ReviewAsync(p, t), reads: true);
        Async<AgentApproval, AgentGrant>("agent.authorize", (s, p, t) => s.Agents.AuthorizeAsync(p, t), reads: true);
        Sync<Empty, AgentStatus>("agent.status", (s, _, _) => s.Agents.Status());
        Async<Empty, bool>("agent.revoke", (s, _, _) => s.Agents.RevokeAsync());
        Sync<InstallationQuery, InstallationState>("engine.installStatus", (_, p, _) => EngineInstaller.Status(p.LastVerified));
        Async<EngineInstall, InstallationState>("engine.install", (s, p, t) => EngineInstaller.InstallAsync(p, s.Offline, t));
        Async<Empty, EngineInfo>("engine.probe", (s, _, t) => s.Engines.RequireEngine().ProbeAsync(cancellationToken: t), reads: true);
        Async<FileInput, HyP3Inspection>("engine.hyp3.inspect", (s, p, t) =>
            s.Engines.RequireEngine().InspectHyP3Async(p.Path, cancellationToken: t), reads: true);
        Async<FileInput, NisarFolderInspection>("engine.nisar.folder", (s, p, t) =>
            s.Engines.RequireEngine().InspectNisarFolderAsync(p.Path, t), reads: true);
        Async<FileInput, AuxiliaryFile>("engine.auxiliary.inspect", (_, p, t) =>
            MintPyEngine.InspectAuxiliaryAsync(p.Path, t), reads: true);
        Async<InspectNisar, NisarInspection>("engine.nisar.inspect", (s, p, t) =>
            s.Engines.RequireEngine().InspectNisarAsync(p.Files, cancellationToken: t), reads: true);
        Async<FileInput, DemInspection>("engine.dem.inspect", (_, p, t) =>
            EngineRuns.InspectDemAsync(p.Path, t), reads: true);
        Async<HyP3Run, JobRecord>("engine.hyp3.validate", (s, p, _) => s.Engines.StartAsync(p, validate: true));
        Async<GunwRun, JobRecord>("engine.gunw.validate", (s, p, _) => s.Engines.StartAsync(p, validate: true));
        Async<HyP3Run, JobRecord>("engine.hyp3.run", (s, p, _) => s.Engines.StartAsync(p));
        Async<GunwRun, JobRecord>("engine.gunw.run", (s, p, _) => s.Engines.StartAsync(p));
        Async<Sme2Run, JobRecord>("engine.sme2.run", (s, p, _) => s.Engines.StartAsync(p));

        Async<JobKey, SoilSeries>("engine.sme2.series", (s, p, t) => s.Engines.ObservationsAsync(p.ProjectId, p.JobId, t), reads: true);
        Async<Sme2Window, SoilTile>("engine.sme2.window", (s, p, t) => s.Engines.WindowAsync(p, t), reads: true);
        Async<Sme2Export, JobRecord>("engine.sme2.export", (s, p, _) => s.Engines.StartAsync(p));

        Sync<ProjectKey, JobIndex>("job.list", (s, p, t) => s.Jobs.List(p.ProjectId, t));
        Sync<JobKey, JobRecord>("job.status", (s, p, _) => s.Jobs.Get(p.ProjectId, p.JobId));
        Sync<JobKey, JobRecord>("job.dismiss", (s, p, _) => s.Jobs.Dismiss(p.ProjectId, p.JobId));
        Async<RetryJob, JobRecord>("job.retry", JobRetries.StartAsync);
        Async<JobKey, JobRecord>("job.wait", (s, p, t) => s.Jobs.WaitAsync(p.ProjectId, p.JobId, t));
        Async<JobKey, Results>("job.results", async (s, p, t) =>
        {
            var record = await s.Jobs.ResultsAsync(p.ProjectId, p.JobId, t);
            return new(record, record.Outputs.Select(o => new Product(o, s.Jobs.OutputPath(record, o.Name))).ToArray());
        });
        void Report<T>(string method, string name) where T : class =>
            Async<JobKey, T>(method, (s, p, t) =>
                s.Jobs.ReadReportAsync<T>(p.ProjectId, p.JobId, name, t));
        Report<AnalysisReport>("result.analysis", "summary.json");
        Report<FusionReport>("result.alignment", "alignment.json");
        Report<FieldReport>("result.comparison", "comparison.json");
        Report<ComparisonBasis>("study.basis", "basis.json");
        Report<RegionReport>("result.regions", "regions.json");
        Async<RegionEvidenceQuery, RegionEvidence>("result.regionEvidence",
            (s, p, t) => s.Studies.RegionEvidenceAsync(p, t), reads: true);
        Report<PlateReport>("result.plates", "plates.json");
        Report<SlopeReport>("result.slope", "slope.json");
        Report<CatalogAreaReport>("result.area", "products/aoi-export.json");
        Report<EngineReport>("result.engine", "engine.json");
        Async<BoundaryRequest, JobRecord>("analysis.boundaries", (s, p, _) => s.Studies.StartAsync(p));
        Report<BoundaryReport>("result.boundaries", "boundaries.json");
        Async<SpatialWindow, BoundaryTile>("boundary.window", (s, p, t) => s.Studies.BoundaryWindowAsync(p, t), reads: true);
        Async<RankRequest, JobRecord>("analysis.ranks", (s, p, _) => s.Studies.StartAsync(p));
        Report<RankReport>("result.ranks", "ranks.json");
        Async<RankWindow, RankTile>("ranks.window", (s, p, t) => s.Studies.RankWindowAsync(p, t), reads: true);
        Async<MoranRequest, JobRecord>("analysis.moran", (s, p, _) => s.Studies.StartAsync(p));
        Report<MoranReport>("result.moran", "moran.json");
        Async<NeighbourRequest, NeighbourTile>("moran.neighbours", (s, p, t) => s.Studies.NeighboursAsync(p, t), reads: true);
        Async<AsterQuery, AsterResult>("terrain.asterSearch", (s, p, t) => s.Offline
            ? throw new DomainException("offline", "ASTER metadata access is disabled for this session.")
            : AsterSearch.SearchAsync(p, t));
        Sync<TerrainInput, TerrainInfo>("terrain.inspect", (_, p, t) => Terrain.Inspect(p, t), reads: true);
        Sync<TerrainWindow, TerrainTile>("terrain.window", (_, p, t) => Terrain.Read(p, t), reads: true);
        Sync<TerrainSettings, TerrainMesh>("terrain.preview", (s, p, t) => s.Studies.TerrainPreview(p, t), reads: true);
        Async<TerrainRequest, JobRecord>("analysis.terrain", (s, p, _) => s.Studies.StartAsync(p));
        Report<TerrainReport>("result.terrain", "terrain.json");
        Async<TerrainLookup, TerrainPart>("terrain.part", (s, p, t) => s.Studies.TerrainPartAsync(p, t), reads: true);
        return methods;
    }
}
