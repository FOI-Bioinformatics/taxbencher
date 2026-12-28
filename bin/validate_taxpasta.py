#!/usr/bin/env python3
"""
Validate taxpasta TSV format.

This script validates that a file conforms to the taxpasta standardized
format requirements before being used in the taxbencher pipeline. The table is
read with the functions of taxpasta_to_bioboxes.py, so column names and rows are
treated as in the conversion.

Usage:
    validate_taxpasta.py <input_file> [--count-column NAME] [--strict]

Author: taxbencher pipeline
"""

import argparse
import logging
import sys
from pathlib import Path
from typing import Dict, List, Tuple
import pandas as pd

# the shared reader lives next to this script in bin/
sys.path.insert(0, str(Path(__file__).resolve().parent))
from taxpasta_to_bioboxes import DEFAULT_COUNT_COLUMN, read_header, select_columns  # noqa: E402


def read_table(input_file: Path, count_column: str) -> Tuple[pd.DataFrame, List[str]]:
    """Columns taxonomy_id and count of the table as text, and the errors of the shared reader."""
    messages: List[str] = []

    class Collector(logging.Handler):
        def emit(self, record):
            messages.append(record.getMessage())

    logger, collector = logging.getLogger(), Collector(level=logging.ERROR)
    logger.addHandler(collector)
    try:
        columns = select_columns(read_header(input_file), count_column, input_file)
    except SystemExit:  # the reader logs an error and stops
        return pd.DataFrame(), messages
    finally:
        logger.removeHandler(collector)
    df = pd.read_csv(input_file, sep='\t', usecols=sorted(columns), index_col=False, dtype=str)
    df.columns = [columns[position] for position in sorted(columns)]
    return df[['taxonomy_id', 'count']].copy(), messages


def validate_taxpasta(input_file: Path, count_column: str = DEFAULT_COUNT_COLUMN) -> Tuple[bool, List[str], Dict[str, any]]:
    """
    Validate taxpasta TSV format.

    Args:
        input_file: Path to taxpasta TSV file
        count_column: Column with the counts of the sample

    Returns:
        Tuple of (is_valid, errors, statistics)
    """
    errors = []
    stats = {}

    # Check file exists
    if not input_file.exists():
        return False, [f"File not found: {input_file}"], {}

    try:
        df, messages = read_table(input_file, count_column)
    except pd.errors.EmptyDataError:
        return False, ["File is empty"], {}
    except Exception as e:
        return False, [f"Cannot parse file as TSV: {e}"], {}
    if messages:
        return False, messages, {}

    # Check taxonomy_id column
    stats['total_entries'] = len(df)

    # Check for missing taxonomy_id
    missing_taxid = df['taxonomy_id'].isna().sum()
    if missing_taxid > 0:
        errors.append(f"Found {missing_taxid} rows with missing taxonomy_id")
        stats['missing_taxonomy_id'] = missing_taxid

    # Check taxonomy_id are valid (convertible to int)
    try:
        df['taxonomy_id_int'] = pd.to_numeric(df['taxonomy_id'], errors='coerce')
        invalid_taxid = df['taxonomy_id_int'].isna().sum()
        if invalid_taxid > 0:
            errors.append(f"Found {invalid_taxid} rows with invalid taxonomy_id (not convertible to integer)")
            stats['invalid_taxonomy_id'] = invalid_taxid
            # Show examples
            invalid_examples = df[df['taxonomy_id_int'].isna()]['taxonomy_id'].head(5).tolist()
            errors.append(f"  Examples: {invalid_examples}")
    except Exception as e:
        errors.append(f"Error validating taxonomy_id: {e}")

    # Check for negative taxonomy_id (0 is taxpasta's "unclassified" and is valid)
    if 'taxonomy_id_int' in df.columns:
        valid_taxids = df['taxonomy_id_int'].dropna()
        if len(valid_taxids) > 0:
            negative_taxid = (valid_taxids < 0).sum()
            if negative_taxid > 0:
                errors.append(f"Found {negative_taxid} rows with negative taxonomy_id")
                stats['negative_taxonomy_id'] = negative_taxid
            stats['unclassified_rows'] = int((valid_taxids == 0).sum())

    # Check count column
    # Empty cells are ignored by the pipeline: in tables of several samples, they stand for taxa of other samples
    stats['empty_count_rows'] = int(df['count'].isna().sum())

    # Check counts are numeric
    df['count_numeric'] = pd.to_numeric(df['count'], errors='coerce')
    invalid = df.loc[df['count_numeric'].isna() & df['count'].notna(), 'count']
    if len(invalid) > 0:
        errors.append(f"Found {len(invalid)} rows with invalid count (not numeric)")
        stats['invalid_count'] = len(invalid)
        # Show examples
        errors.append(f"  Examples: {invalid.head(5).tolist()}")

    # Check for negative counts (taxpasta writes 0 for taxa with no directly assigned reads)
    if 'count_numeric' in df.columns:
        valid_counts = df['count_numeric'].dropna()
        if (valid_counts > 0).sum() == 0:
            errors.append("No row has a positive count; the profile is empty")
        if len(valid_counts) > 0:
            negative_count = (valid_counts < 0).sum()
            if negative_count > 0:
                errors.append(f"Found {negative_count} rows with negative count")
                stats['negative_count'] = negative_count
            stats['zero_count_rows'] = int((valid_counts == 0).sum())

            # Statistics on counts
            stats['total_reads'] = int(valid_counts.sum())
            stats['min_count'] = int(valid_counts.min())
            stats['max_count'] = int(valid_counts.max())
            stats['mean_count'] = float(valid_counts.mean())

    # Check for duplicates
    if 'taxonomy_id_int' in df.columns:
        valid_df = df.dropna(subset=['taxonomy_id_int'])
        duplicates = valid_df['taxonomy_id_int'].duplicated().sum()
        if duplicates > 0:
            errors.append(f"Found {duplicates} duplicate taxonomy_id entries")
            stats['duplicate_taxonomy_id'] = duplicates
            # Show examples
            dup_taxids = valid_df[valid_df['taxonomy_id_int'].duplicated(keep=False)]['taxonomy_id'].head(10).tolist()
            errors.append(f"  Examples: {dup_taxids}")

    # Count valid rows
    if 'taxonomy_id_int' in df.columns and 'count_numeric' in df.columns:
        valid_rows = df.dropna(subset=['taxonomy_id_int', 'count_numeric'])
        valid_rows = valid_rows[
            (valid_rows['taxonomy_id_int'] > 0) &
            (valid_rows['count_numeric'] > 0)
        ]
        stats['valid_rows'] = len(valid_rows)
        stats['unique_taxa'] = valid_rows['taxonomy_id_int'].nunique()

    is_valid = len(errors) == 0
    return is_valid, errors, stats


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description='Validate taxpasta TSV format',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='''
Examples:
  # Validate a taxpasta file
  validate_taxpasta.py sample1_kraken2.tsv

  # Validate one sample of a table with one column per sample
  validate_taxpasta.py --count-column sample1_run1_db1.kraken2.kraken2.report kraken2_db1.tsv

  # Validate multiple files
  for f in *.tsv; do validate_taxpasta.py "$f"; done

Format requirements:
  - Tab-separated values (TSV), may be gzipped (.gz)
  - Header row with column names
  - Required columns: taxonomy_id, count (or the column given with --count-column)
  - taxonomy_id: integer, 0 for unclassified
  - count: number, not negative; empty cells are ignored
  - No duplicate taxonomy_id values
        '''
    )
    parser.add_argument('input_file', type=Path, help='Input taxpasta TSV file')
    parser.add_argument('--count-column', default=DEFAULT_COUNT_COLUMN, metavar='NAME',
                       help='Column with the counts of the sample, as count_column in the samplesheet (default: %(default)s)')
    parser.add_argument('--strict', action='store_true',
                       help='Exit with status 1 if problems are found')

    args = parser.parse_args()

    print(f"Validating: {args.input_file}")
    print("-" * 60)

    is_valid, errors, stats = validate_taxpasta(args.input_file, args.count_column)

    # Print statistics
    if stats:
        print("\nStatistics:")
        for key, value in stats.items():
            print(f"  {key}: {value}")

    # Print errors
    if errors:
        print("\nValidation Issues:")
        for error in errors:
            print(f"  ✗ {error}")

    # Print result
    print("\n" + "-" * 60)
    if is_valid:
        print("✓ VALID: File conforms to taxpasta format")
        return 0
    else:
        print("✗ INVALID: File has format issues")
        print("\nPlease fix the issues above before using this file.")
        return 1 if args.strict else 0


if __name__ == '__main__':
    sys.exit(main())
