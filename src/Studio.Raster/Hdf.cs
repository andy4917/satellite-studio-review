using System.Globalization;
using System.IO.MemoryMappedFiles;
using System.Numerics;
using PureHDF;
using PureHDF.Selections;
using PureHDF.VOL.Native;

namespace Studio.Raster;

/// <summary>PureHDF requires the on-disk element type, even for a numeric conversion.</summary>
internal static class Hdf
{
    internal static T WithFile<T>(string path, Func<IH5Group, T> read)
    {
        try
        {
            using var source = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read, bufferSize: 1);
            using var stream = OpenReader(source);
            using var file = H5File.Open(stream, leaveOpen: true);
            return read(file);
        }
        // PureHDF 2.2 uses System.Exception for some unsupported encodings.
        // I/O errors, cancellation and validation exceptions retain their types.
        catch (Exception error) when (error.GetType() == typeof(Exception) ||
            error is NotSupportedException or EndOfStreamException or FormatException or
                KeyNotFoundException or OverflowException or InvalidCastException)
        {
            throw new RasterInputException("raster_hdf5_decode", "HDF5 파일을 해석할 수 없습니다. 파일 형식과 손상 여부를 확인하세요.", error);
        }
    }

    private static Stream OpenReader(FileStream source)
    {
        if (OperatingSystem.IsWindows() && source.Length is > 0 and <= RasterLimits.BlockBytes)
        {
            try
            {
                using var map = MemoryMappedFile.CreateFromFile(source, null, 0, MemoryMappedFileAccess.Read,
                    HandleInheritability.None, leaveOpen: true);
                return map.CreateViewStream(0, source.Length, MemoryMappedFileAccess.Read);
            }
            catch (Exception ex) when (ex is IOException or PlatformNotSupportedException)
            {
                source.Position = 0;
            }
        }
        return new BufferedStream(source, 16 * 1024);
    }

    internal static IH5Dataset Required(IH5Group file, string name)
    {
        if (!file.LinkExists(name) || file.Get(name) is not IH5Dataset data)
            throw new InvalidDataException($"Missing HDF5 dataset: {name}.");
        return data;
    }

    internal static int[] Dimensions(IH5Dataset data, int rank)
    {
        var shape = data.Space.Dimensions;
        if (shape.Length != rank || shape.Any(size => size is 0 or > int.MaxValue))
            throw new InvalidDataException($"{data.Name} must have {rank} nonempty, addressable dimensions.");
        if (data.Layout.Class == H5DataLayoutClass.VirtualStorage)
            throw new InvalidDataException($"Virtual storage is unsupported for {data.Name}.");
        return Array.ConvertAll(shape, size => (int)size);
    }

    internal static string? Attribute(IH5Object owner, string name)
    {
        if (!owner.AttributeExists(name))
            return null;
        var attribute = owner.Attribute(name);
        if (attribute.Space.Type == H5DataspaceType.Null ||
            attribute.Space.Dimensions.Any(size => size != 1) ||
            attribute.Type.Size is <= 0 or > 4096)
            throw new InvalidDataException($"Expected a scalar HDF5 attribute: {name}.");
        var text = attribute.Type.Class switch
        {
            H5DataTypeClass.String or H5DataTypeClass.VariableLength => attribute.Read<string[]>()[0],
            _ => Numeric(attribute.Type, attribute, null, null)[0].ToString("R", CultureInfo.InvariantCulture)
        };
        return text?.TrimEnd('\0').Trim() ??
            throw new InvalidDataException($"Missing value for HDF5 attribute {name}.");
    }

    internal static double[] Markers(IH5Attribute attribute)
    {
        // A missing_value vector is metadata, never an unbounded raster array.
        long bytes = attribute.Type.Size;
        if (bytes is <= 0 or > 4096 || attribute.Space.Type == H5DataspaceType.Null)
            throw new InvalidDataException($"Invalid NoData attribute: {attribute.Name}.");
        foreach (ulong size in attribute.Space.Dimensions)
        {
            if (size is 0 or > 65536 || bytes > 65536 / (long)size)
                throw new InvalidDataException($"NoData metadata exceeds 64 KiB: {attribute.Name}.");
            bytes *= (long)size;
        }
        if (attribute.Type.Class is not (H5DataTypeClass.String or H5DataTypeClass.VariableLength))
            return Numeric(attribute.Type, attribute, null, null);
        var text = attribute.Read<string[]>();
        // MintPy 1.6.4 writes this literal when a HyP3 source has no NoData
        // sentinel. An explicit numeric _FillValue remains independent.
        if (attribute.Name is ("NO_DATA_VALUE" or "NoDataValue" or "NoData")
            && text.Length == 1 && string.Equals(text[0]?.Trim(), "none", StringComparison.OrdinalIgnoreCase))
            return [];
        return Array.ConvertAll(text, value =>
        {
            var literal = value.AsSpan().TrimEnd('\0');
            if (!double.TryParse(literal, NumberStyles.Float, CultureInfo.InvariantCulture, out double marker))
                throw new InvalidDataException($"Invalid NoData declaration: {attribute.Name}.");
            // TryParse accepts underflow as zero. Never let that erase an observed zero.
            int exponent = literal.IndexOfAny('e', 'E');
            if (marker == 0 && (exponent < 0 ? literal : literal[..exponent]).ContainsAnyInRange('1', '9'))
                throw new InvalidDataException($"NoData underflow: {attribute.Name}.");
            return marker;
        });
    }

    internal static string[] Strings(IH5Dataset data, ReadBudget budget)
    {
        if (data.Type.Class is not (H5DataTypeClass.String or H5DataTypeClass.VariableLength)
            || data.Type.Size is <= 0 or > 64)
            throw new InvalidDataException($"{data.Name} must contain acquisition date strings.");
        budget.CheckChunk(data);
        return data.Read<string[]>();
    }

    internal static double[] Numbers(IH5Dataset data, ulong[] start, ulong[] size, H5DatasetAccess access = default)
    {
        var selection = new HyperslabSelection(start.Length, start, size);
        return Numeric(data.Type, null, data, selection, access: access);
    }

    /// <summary>Chunk identifiers are dataset-local. Retain one bounded cache per open dataset.</summary>
    internal sealed class TileReader(IH5Dataset data)
    {
        private readonly H5DatasetAccess _access = new(ChunkCache: ChunkCache.DefaultReadingChunkCacheFactory());
        internal IH5Dataset Data => data;

        internal double[] Read(RasterWindow tile, int? epoch = null)
        {
            ulong r = (ulong)tile.Row, c = (ulong)tile.Column;
            ulong h = (ulong)tile.Height, w = (ulong)tile.Width;
            return epoch.HasValue
                ? Numbers(data, [(ulong)epoch.Value, r, c], [1, h, w], _access)
                : Numbers(data, [r, c], [h, w], _access);
        }
    }

    internal sealed class PlaneBuffer
    {
        private readonly IH5Dataset _data;
        private readonly H5DatasetAccess _access = new(ChunkCache: new SimpleReadingChunkCache(16, 1024 * 1024));
        private readonly int _capacity;
        private SeriesBuffer? _storage;
        internal int Rows { get; }
        internal int Columns { get; }

        internal PlaneBuffer(IH5Dataset data, ReadBudget budget, int capacity)
        {
            _data = data;
            _capacity = capacity;
            if (budget.CheckChunk(data) == 0)
            {
                Rows = 1;
                Columns = (int)data.Space.Dimensions[1];
                return;
            }
            var shape = data.Layout.Chunks;
            if (shape.Length != 2)
                throw new InvalidDataException("Expected one chunk dimension per raster axis.");
            Rows = (int)shape[0];
            Columns = (int)shape[1];
        }

        internal static int Grow(int current, int count, int capacity) =>
            count <= current ? current : Math.Max(count, Math.Min(capacity, current * 2));

        private SeriesBuffer Storage(int count)
        {
            if (count < 1 || count > PlaneReader.MaximumCells || _capacity != 0 && count > _capacity)
                throw new ArgumentOutOfRangeException(nameof(count));
            if (_capacity == 0) return new SeriesBuffer(_data, count, null, _access);
            int size = Grow(_storage?.Capacity ?? 0, count, _capacity);
            if (_storage is null || size != _storage.Capacity)
                _storage = new SeriesBuffer(_data, size, null, _access);
            return _storage;
        }

        internal double[] Read(Selection selection, int count) => Storage(count).ReadPlane(selection, count);

        internal static IEnumerable<(int Row, int Column, int Offset, int Length)> Runs(RasterWindow tile,
            int rows, int columns, CancellationToken token)
        {
            int count = checked(tile.Height * tile.Width);
            foreach (var part in ReadBudget.ChunkTiles(tile, count, rows, columns))
                for (int row = part.Row; row < part.Row + part.Height; row++)
                {
                    token.ThrowIfCancellationRequested();
                    int index = (row - tile.Row) * tile.Width + (part.Column - tile.Column);
                    yield return (row, part.Column, index, part.Width);
                }
        }

        internal double[] Read(RasterWindow tile, CancellationToken token)
        {
            token.ThrowIfCancellationRequested();
            int count = checked(tile.Height * tile.Width);
            if (Rows == 1 || tile.Height == 1 || tile.Column / Columns == (tile.Column + tile.Width - 1) / Columns)
                return Read(new HyperslabSelection(2, [(ulong)tile.Row, (ulong)tile.Column],
                    [(ulong)tile.Height, (ulong)tile.Width]), count);

            // Read each compressed block once per window and scatter to the native row order.
            IEnumerable<Step> Steps(bool destination)
            {
                var coordinates = new ulong[destination ? 1 : 2];
                foreach (var (row, column, offset, length) in Runs(tile, Rows, Columns, token))
                {
                    // PureHDF advances the coordinates in place between steps.
                    coordinates[0] = (ulong)(destination ? offset : row);
                    if (!destination) coordinates[1] = (ulong)column;
                    yield return new Step(coordinates, (ulong)length);
                }
            }
            var from = new DelegateSelection((ulong)count, _ => Steps(false));
            var to = new DelegateSelection((ulong)count, _ => Steps(true));
            return Storage(count).ReadPlane(from, count, to);
        }
    }

    internal sealed record SeriesChunk(int Days, int Rows, int Columns, H5DatasetAccess Access, long ExtraBytes)
    {
        internal static SeriesChunk? Open(IH5Dataset data, RasterWindow window, int depth, ReadBudget budget, bool scan)
        {
            if (data.Type.Class == H5DataTypeClass.FloatingPoint ? data.Type.Size is not (4 or 8) :
                data.Type.Size is not (1 or 2 or 4 or 8))
                throw new InvalidDataException($"Unsupported numeric encoding for {data.Name}.");
            long bytes = budget.CheckChunk(data);
            if (bytes == 0) return null;
            var shape = data.Layout.Chunks;
            if (shape.Length != 3)
                throw new InvalidDataException("Expected one chunk dimension per displacement axis.");

            // Retain a row of chunks only when it spans output blocks. Never
            // share a cache between datasets or beyond the source file lease.
            int slots = 1;
            if (scan && budget.ScanCapacity(depth) / window.Width < Math.Min((int)shape[1], window.Height))
            {
                long spare = Math.Max(0, budget.Bytes / 2 - RasterLimits.BlockBytes);
                long limit = Math.Min(spare, Math.Min(budget.Bytes / 8, 2 * RasterLimits.BlockBytes));
                slots = (int)Math.Clamp(limit / bytes, 1, 2048);
            }
            var access = new H5DatasetAccess(ChunkCache: new SimpleReadingChunkCache(slots, (ulong)(slots * bytes)));
            return new((int)shape[0], (int)shape[1], (int)shape[2], access, (slots - 1) * bytes);
        }
    }

    /// <summary>One bounded, reusable decode buffer for a single numeric dataset.
    /// PureHDF reads the source type. A double dataset needs no conversion array.</summary>
    internal sealed class SeriesBuffer(IH5Dataset data, int capacity, SeriesChunk? chunk, H5DatasetAccess? access = null)
    {
        private Array? _source;
        private double[]? _converted;
        internal int Capacity => capacity;

        internal double[] ReadPlane(Selection selection, int count, Selection? target = null) =>
            Numeric(data.Type, null, data, selection, this, count, target: target);

        internal ReadOnlySpan<double> Read(RasterWindow tile, int first, int days)
        {
            int count = checked(tile.Height * tile.Width * days);
            var selection = new HyperslabSelection(3, [(ulong)first, (ulong)tile.Row, (ulong)tile.Column],
                [(ulong)days, (ulong)tile.Height, (ulong)tile.Width]);
            return Numeric(data.Type, null, data, selection, this, count).AsSpan(0, count);
        }

        internal T[] Decode<T>(Selection selection, int count, Selection? target) where T : unmanaged
        {
            var raw = (T[])(_source ??= new T[capacity]);
            ((NativeDataset)data).Read(chunk?.Access ?? access ?? new H5DatasetAccess(),
                raw.AsSpan(0, count), selection, target, target is null ? null : [(ulong)count]);
            return raw;
        }

        internal double[] Convert<T>(T[] source, int count) where T : INumberBase<T>
        {
            var result = _converted ??= new double[capacity];
            for (int i = 0; i < count; i++)
                result[i] = double.CreateChecked(source[i]);
            return result;
        }
    }

    private static double[] Numeric(IH5DataType type, IH5Attribute? attribute,
        IH5Dataset? data, Selection? selection, SeriesBuffer? buffer = null, int count = 0,
        H5DatasetAccess access = default, Selection? target = null)
    {
        T[] Read<T>() where T : unmanaged => buffer is not null
            ? buffer.Decode<T>(selection!, count, target)
            : attribute is null ? ((NativeDataset)data!).Read<T[]>(access, fileSelection: selection) : attribute.Read<T[]>();

        double[] ConvertValues<T>() where T : unmanaged, INumberBase<T> =>
            buffer is not null ? buffer.Convert(Read<T>(), count) :
                Array.ConvertAll(Read<T>(), value => double.CreateChecked(value));

        if (type.Class == H5DataTypeClass.Enumerated)
            type = type.Enumeration.BaseType;
        return (type.Class, type.Size) switch
        {
            (H5DataTypeClass.FloatingPoint, 8) => Read<double>(),
            (H5DataTypeClass.FloatingPoint, 4) => ConvertValues<float>(),
            (H5DataTypeClass.FixedPoint, 8) => type.FixedPoint.IsSigned ? ConvertValues<long>() : ConvertValues<ulong>(),
            (H5DataTypeClass.FixedPoint, 4) => type.FixedPoint.IsSigned ? ConvertValues<int>() : ConvertValues<uint>(),
            (H5DataTypeClass.FixedPoint, 2) => type.FixedPoint.IsSigned ? ConvertValues<short>() : ConvertValues<ushort>(),
            (H5DataTypeClass.FixedPoint, 1) => type.FixedPoint.IsSigned ? ConvertValues<sbyte>() : ConvertValues<byte>(),
            _ => throw new InvalidDataException($"Unsupported numeric encoding for {attribute?.Name ?? data?.Name}.")
        };
    }
}
