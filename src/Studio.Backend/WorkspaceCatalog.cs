using System.Security.Cryptography;
using System.Text.Json;
using Microsoft.Data.Sqlite;

namespace Studio.Backend;

public sealed record CatalogReport(int Projects, int Jobs, int Reused, int Refreshed, int Unreadable);

internal enum IndexScope { Projects, Jobs, All }

internal sealed class WorkspaceCatalog : IDisposable
{
    private const int AppId = 0x53534331;
    private const int Format = 1;
    internal const string FileName = ".studio-catalog-v1.sqlite";
    private readonly SqliteConnection _db;
    private readonly SqliteCommand _find, _save, _seen;
    private readonly SqliteTransaction _tx;
    private int _projects, _jobs, _reused;
    internal int Unreadable { get; set; }

    internal CatalogReport Report() => new(_projects, _jobs, _reused, _projects + _jobs - _reused, Unreadable);

    private WorkspaceCatalog(SqliteConnection connection, bool create)
    {
        _db = connection;
        Execute("PRAGMA trusted_schema=OFF; PRAGMA temp_store=MEMORY; PRAGMA cache_size=-2048;");
        if (create)
        {
            Execute($"""
                BEGIN IMMEDIATE;
                CREATE TABLE records (
                    project BLOB NOT NULL CHECK(length(project)=16), item BLOB NOT NULL CHECK(length(item)=16),
                    seal BLOB NOT NULL CHECK(length(seal)=32), payload BLOB NOT NULL CHECK(length(payload)<=4096),
                    PRIMARY KEY(item,project)
                ) WITHOUT ROWID;
                PRAGMA application_id={AppId};
                PRAGMA user_version={Format};
                COMMIT;
                """);
        }
        else if (Scalar("PRAGMA application_id") != AppId || Scalar("PRAGMA user_version") != Format)
            throw new InvalidDataException("Unsupported catalog.");
        Execute("CREATE TEMP TABLE visited(project BLOB, item BLOB, PRIMARY KEY(item,project)) WITHOUT ROWID;");
        _tx = _db.BeginTransaction(deferred: true);
        const string match = "project=$p AND item=$i";
        _find = Prepare("SELECT seal,payload FROM records WHERE " + match + " AND length(seal)=32 AND length(payload)<=4096", "$p", "$i");
        _save = Prepare("INSERT OR REPLACE INTO records VALUES($p,$i,$s,$v)", "$p", "$i", "$s", "$v");
        _seen = Prepare("INSERT OR IGNORE INTO visited VALUES($p,$i)", "$p", "$i");
    }

    private void Execute(string sql)
    {
        using var command = _db.CreateCommand();
        command.CommandText = sql;
        command.ExecuteNonQuery();
    }

    private long Scalar(string sql)
    {
        using var command = _db.CreateCommand();
        command.CommandText = sql;
        return (long)command.ExecuteScalar()!;
    }

    private SqliteCommand Prepare(string sql, params string[] keys)
    {
        var command = _db.CreateCommand();
        command.Transaction = _tx;
        command.CommandText = sql;
        foreach (var key in keys) command.Parameters.Add(key, SqliteType.Blob);
        command.Prepare();
        return command;
    }

    internal static WorkspaceCatalog Open(string root)
    {
        Workspace.CheckRedirect(root);
        string file = Path.Combine(root, FileName);
        bool create = !File.Exists(file);
        foreach (var suffix in new[] { "", "-wal", "-shm", "-journal" })
        {
            try
            {
                Workspace.RequireRegularFile(file + suffix);
                if (create) throw new InvalidDataException("Existing catalog side file.");
            }
            catch (FileNotFoundException) { }
        }

        var db = new SqliteConnection(new SqliteConnectionStringBuilder
        {
            DataSource = file,
            Mode = create ? SqliteOpenMode.ReadWriteCreate : SqliteOpenMode.ReadWrite,
            Cache = SqliteCacheMode.Private,
            Pooling = false,
            DefaultTimeout = 1
        }.ToString());
        try
        {
            db.Open();
            return new WorkspaceCatalog(db, create);
        }
        catch { db.Dispose(); throw; }
    }

    // A hit binds the source bytes, record identity and projection, including same-size replacements.
    private static byte[] Seal(byte[] fileHash, byte[] project, byte[] item, byte[] payload) =>
        SHA256.HashData([.. fileHash, .. project, .. item, .. payload]);

    internal T Read<T>(Guid projectId, Guid itemId, string path, Func<FileStream, T> decode)
    {
        Workspace.RequireRegularFile(path);
        using var file = File.OpenRead(path);
        if (file.Length > StudioJson.MaxMetadataBytes) throw new InvalidDataException("Metadata exceeds 32 MiB.");
        var hash = SHA256.HashData(file);
        var project = projectId.ToByteArray();
        var item = itemId.ToByteArray();
        Bind(_find);
        using (var row = _find.ExecuteReader())
        {
            if (row.Read() && row[0] is byte[] seal && row[1] is byte[] data &&
                seal.AsSpan().SequenceEqual(Seal(hash, project, item, data)))
            {
                try
                {
                    if (JsonSerializer.Deserialize<T>(data, StudioJson.ReadOptions) is { } cached)
                    {
                        _reused++;
                        Visit();
                        return cached;
                    }
                }
                catch (JsonException) { }
            }
        }

        file.Position = 0;
        var value = decode(file);
        if (value is null) return value;
        var payload = JsonSerializer.SerializeToUtf8Bytes(value, StudioJson.Options);
        if (payload.Length > 4096) return value;
        Bind(_save);
        _save.Parameters[2].Value = Seal(hash, project, item, payload);
        _save.Parameters[3].Value = payload;
        _save.ExecuteNonQuery();
        Visit();
        return value;

        void Visit()
        {
            Bind(_seen);
            _seen.ExecuteNonQuery();
            if (itemId == Guid.Empty) _projects++;
            else _jobs++;
        }

        void Bind(SqliteCommand command)
        {
            command.Parameters[0].Value = project;
            command.Parameters[1].Value = item;
        }
    }

    internal void Finish(IndexScope scope)
    {
        using var prune = _db.CreateCommand();
        prune.Transaction = _tx;
        const string missing = "NOT EXISTS (SELECT 1 FROM visited v WHERE v.project=records.project AND v.item=records.item)";
        prune.CommandText = scope switch
        {
            IndexScope.Projects => "DELETE FROM records WHERE item=zeroblob(16) AND " + missing,
            IndexScope.Jobs => "DELETE FROM records WHERE item<>zeroblob(16) AND " + missing,
            IndexScope.All => "DELETE FROM records WHERE " + missing,
            _ => throw new ArgumentOutOfRangeException(nameof(scope))
        };
        prune.ExecuteNonQuery();
        _tx.Commit();
    }

    public void Dispose()
    {
        _find.Dispose();
        _save.Dispose();
        _seen.Dispose();
        _tx.Dispose();
        _db.Dispose();
    }
}

public sealed partial class Workspace
{
    private readonly SemaphoreSlim _catalogGate = new(1, 1);
    private bool _catalogUnavailable;
    internal const int ProjectIndexThreshold = 64;
    internal const int JobIndexThreshold = 256;

    // An indexed scan may take the writer lock. Never acquire those two in reverse order.
    internal static bool UseIndex(bool large, bool writing) => large && !writing;

    internal T Indexed<T>(IndexScope scope, bool large, CancellationToken token, Func<WorkspaceCatalog?, T> scan)
    {
        if (!OperatingSystem.IsWindows() || !UseIndex(large, _writer.IsHeldByCurrentThread)) return scan(null);
        _catalogGate.Wait(token);
        try
        {
            token.ThrowIfCancellationRequested();
            if (!_catalogUnavailable)
            {
                try
                {
                    using var catalog = WorkspaceCatalog.Open(Path.GetDirectoryName(_projects)!);
                    var result = scan(catalog);
                    token.ThrowIfCancellationRequested();
                    catalog.Finish(scope);
                    return result;
                }
                catch (Exception e) when (e is SqliteException or IOException or UnauthorizedAccessException
                    or InvalidDataException or DllNotFoundException or EntryPointNotFoundException or TypeInitializationException)
                {
                    _catalogUnavailable = true;
                    Console.Error.WriteLine("catalog_unavailable");
                }
            }
        }
        finally { _catalogGate.Release(); }
        return scan(null);
    }
}
