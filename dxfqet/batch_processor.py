"""Batch processor usable without Qt and from the GUI worker thread."""
from dataclasses import dataclass
from pathlib import Path
from datetime import datetime
import logging
from .dxf_reader import load_dxf, Cancelled
from .qet_exporter import export_element
from .acad_attribute_mapping import collect_dxf_attributes, write_information
from .qet_validator import validate_element

@dataclass
class Result:
    source: Path
    output: Path | None
    status: str
    warnings: list[str]
    message: str = ''

def collect_files(paths, recursive=False):
    files=[]
    for p in map(Path,paths):
        if p.is_file() and p.suffix.lower()=='.dxf': files.append(p)
        elif p.is_dir(): files.extend(p.rglob('*.dxf') if recursive else p.glob('*.dxf'))
    return sorted(set(p.resolve() for p in files))

def process(files, output_dir, *, scale=1.0, overwrite=False, log=None, progress=None, cancelled=None, styles=None):
    output_dir=Path(output_dir)
    output_dir.mkdir(parents=True,exist_ok=True)
    results=[]
    # Reserve output names even if conversion later fails or is skipped.
    # Use case-insensitive keys because the application runs on Windows.
    reserved_names = set()
    for index,source in enumerate(files):
        if cancelled and cancelled(): break
        source=Path(source)
        original_output = output_dir/(source.stem+'.elmt')
        output = original_output
        suffix = 2
        # Preserve the original filename for the first occurrence. For subsequent
        # occurrences choose a free suffix, never overwriting an existing suffix.
        while output.name.casefold() in reserved_names or (output != original_output and output.exists()):
            output = output_dir/f'{source.stem}_{suffix:03d}.elmt'
            suffix += 1
        reserved_names.add(output.name.casefold())
        if output != original_output and log:
            log(f'[INFO] {source}: output renamed {original_output.name} -> {output.name}')
        try:
            if output.exists() and not overwrite:
                result=Result(source,output,'SKIPPED',[], 'Output exists')
            else:
                drawing=load_dxf(source,cancel=cancelled)
                export_element(drawing,output,scale=scale,name=source.name[:-4] if source.suffix.lower() == ".dxf" else source.stem,styles=styles)
                # Preserve AutoCAD ATTRIB values in QET element information.
                # The original DXF attribute names become normalized custom keys.
                try:
                    attributes = collect_dxf_attributes(source)
                    if attributes:
                        write_information(output, attributes)
                        if log: log(f'[INFO] {source.name}: {len(attributes)} DXF attributes imported')
                except Exception as attr_error:
                    drawing.warnings.append(f'Attribute import failed: {attr_error}')
                errors=validate_element(output)
                if errors:
                    output.unlink(missing_ok=True)
                    result=Result(source,None,'ERROR',drawing.warnings,'; '.join(errors))
                else:
                    result=Result(source,output,'WARNING' if drawing.warnings else 'OK',drawing.warnings,
                                  f'{len(drawing.shapes)} shapes; {drawing.resolved_entities} entities')
        except Cancelled:
            break
        except ValueError as exc:
            if str(exc) == 'No supported geometry to export':
                result=Result(source,None,'ERROR',[],diagnose_empty_geometry(source))
            else:
                result=Result(source,None,'ERROR',[],str(exc))
        except Exception as exc:
            result=Result(source,None,'ERROR',[],str(exc))
        results.append(result)
        if log:
            log(f'[{result.status}] {source.name}: {result.message}')
            for warning in result.warnings: log(f'[WARNING] {source.name}: {warning}')
        if progress: progress(index+1,len(files))
    return results

def diagnose_empty_geometry(path):
    """Report observed DXF structure, not guessed causes."""
    try:
        import ezdxf
        from collections import Counter
        doc = ezdxf.readfile(str(path))
        model = doc.modelspace()
        types = Counter(e.dxftype() for e in model)
        layouts = [(layout.name, len(layout)) for layout in doc.layouts
                   if layout.name.lower() != 'model']
        blocks = [(block.name, len(block)) for block in doc.blocks
                  if not block.name.startswith('*') and len(block)]
        parts = [f'Modelspace: {len(model)} entities']
        if types:
            parts.append('types: ' + ', '.join(f'{k}={v}' for k,v in types.most_common(8)))
        parts.append(f'block definitions: {len(blocks)}')
        if layouts:
            parts.append('layouts: ' + ', '.join(f'{name}={count}' for name,count in layouts[:5]))
        if not model and blocks:
            reason = 'No Modelspace entities; geometry may be stored in block definitions.'
        elif not model and any(count for _,count in layouts):
            reason = 'Modelspace empty; objects detected in Paperspace.'
        elif types:
            reason = 'No supported geometry produced from Modelspace objects; check object types and INSERT references.'
        else:
            reason = 'No convertible geometry detected.'
        return reason + ' DXF details: ' + '; '.join(parts)
    except Exception as exc:
        return f'No supported geometry; DXF diagnostics unavailable: {exc}'
