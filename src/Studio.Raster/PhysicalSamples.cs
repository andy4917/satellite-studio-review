using PureHDF;

namespace Studio.Raster;

internal readonly record struct PhysicalSamples(HashSet<double> Missing, double Factor, double Offset)
{
    internal double Decode(double raw)
    {
        if (!double.IsFinite(raw) || Missing.Count != 0 && Missing.Contains(raw)) return double.NaN;
        if (Factor == 1 && Offset == 0) return raw;
        double value = raw * Factor + Offset;
        return double.IsFinite(value) ? value :
            throw new InvalidDataException("The unpacked sample is outside the finite range.");
    }

    internal static PhysicalSamples Read(IH5Group file, IH5Dataset data, HashSet<double> missing, bool categorical)
    {
        static bool Declared(IH5Object owner)
        {
            bool packed = false;
            foreach (var a in owner.Attributes())
            {
                if (a.Name is "scale_factor" or "add_offset") packed = true;
                else if (a.Name.Equals("scale_factor", StringComparison.OrdinalIgnoreCase) ||
                         a.Name.Equals("add_offset", StringComparison.OrdinalIgnoreCase) ||
                         a.Name.Equals("scaleFactor", StringComparison.OrdinalIgnoreCase) ||
                         a.Name.Equals("addOffset", StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException($"Unsupported packing attribute {a.Name}. Use scale_factor or add_offset.");
            }
            return packed;
        }

        bool local = Declared(data), shared = Declared(file);
        if (!local && !shared) return new(missing, 1, 0);
        if (local && shared)
            throw new InvalidDataException("Choose a single scope for HDF5 packing.");
        if (shared && file.Children().OfType<IH5Dataset>().Any(d => d.Name != data.Name && d.Space.Rank >= 2))
            throw new InvalidDataException("Each spatial dataset in a mixed file must declare its own packing.");

        IH5Object owner = local ? data : file;
        double Parameter(string name, double fallback)
        {
            if (Hdf.Attribute(owner, name) is not { } text) return fallback;
            if (owner.Attribute(name).Type.Class == H5DataTypeClass.Enumerated)
                throw new InvalidDataException($"Expected a numeric value for {name}.");
            double value = RasterMetadata.Number(text, name);
            int exponent = text.IndexOfAny(['E', 'e']);
            if (value == 0 && text.AsSpan(0, exponent < 0 ? text.Length : exponent).ContainsAnyInRange('1', '9'))
                throw new InvalidDataException($"Packing parameter underflow for {name}.");
            return value;
        }

        double factor = Parameter("scale_factor", 1);
        double offset = Parameter("add_offset", 0);
        if (factor == 0 || categorical && (factor != 1 || offset != 0))
            throw new InvalidDataException($"Invalid packing for {data.Name}.");
        if (data.Type.Class == H5DataTypeClass.FixedPoint && data.Type.Size == 8)
            throw new InvalidDataException("Packed 64-bit integers cannot be decoded losslessly as Float64.");
        return new(missing, factor, offset);
    }
}
